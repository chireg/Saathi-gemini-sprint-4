package com.saathi.app

import com.saathi.app.network.SaathiWsClient
import com.saathi.app.protocol.ServerMessage
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okio.ByteString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class SaathiWsClientTest {

    private class FakeWebSocket : WebSocket {
        var closedCount = 0
        override fun request(): Request = Request.Builder().url("http://127.0.0.1:8080/ws").build()
        override fun queueSize(): Long = 0L
        override fun send(text: String): Boolean = true
        override fun send(bytes: ByteString): Boolean = true
        override fun close(code: Int, reason: String?): Boolean {
            closedCount += 1
            return true
        }
        override fun cancel() = Unit
    }

    private fun fakeResponse(): Response = Response.Builder()
        .request(Request.Builder().url("http://127.0.0.1:8080/ws").build())
        .protocol(Protocol.HTTP_1_1)
        .code(101)
        .message("Switching Protocols")
        .build()

    @Test
    fun supersededSocketCallbacksAreCompletelyIgnored() {
        var openCount = 0
        var closedCount = 0
        var failureCount = 0
        var protocolErrorCount = 0
        val received = mutableListOf<ServerMessage>()

        val client = SaathiWsClient(object : SaathiWsClient.Listener {
            override fun onOpen() { openCount += 1 }
            override fun onServerMessage(message: ServerMessage) { received.add(message) }
            override fun onAudioChunk(pcm24kLeMono: ByteArray) = Unit
            override fun onClosed(reason: String) { closedCount += 1 }
            override fun onFailure(message: String) { failureCount += 1 }
            override fun onProtocolError(message: String) { protocolErrorCount += 1 }
        })

        val oldSocket = FakeWebSocket()
        val oldListener = client.attachSocketForTest(oldSocket)
        oldListener.onOpen(oldSocket, fakeResponse())
        assertTrue(client.isConnected())
        assertEquals(1, openCount)

        // Supersede oldSocket with newSocket (mirrors reconnect flow).
        client.close("reconnect")
        assertFalse(client.isConnected())
        assertEquals(1, oldSocket.closedCount)

        val newSocket = FakeWebSocket()
        val newListener = client.attachSocketForTest(newSocket)
        newListener.onOpen(newSocket, fakeResponse())
        assertTrue(client.isConnected())
        assertEquals(2, openCount)

        // Late callbacks from oldSocket must NOT clobber connected or trigger reconnects!
        oldListener.onClosing(oldSocket, 1000, "reconnect")
        oldListener.onClosed(oldSocket, 1000, "reconnect")
        oldListener.onFailure(oldSocket, IOException("stale"), null)
        oldListener.onMessage(oldSocket, """{"type":"stopped","reason":"stale"}""")
        assertTrue(client.isConnected())
        assertEquals(0, closedCount)
        assertEquals(0, failureCount)
        assertTrue(received.isEmpty())

        // Malformed JSON on active socket must NOT trigger onFailure (no reconnect storm).
        newListener.onMessage(newSocket, """{"type":"unknown_bad_frame"}""")
        assertTrue(client.isConnected())
        assertEquals(0, failureCount)
        assertEquals(1, protocolErrorCount)

        // Real close on active socket still reports normally.
        newListener.onClosed(newSocket, 1000, "normal")
        assertFalse(client.isConnected())
        assertEquals(1, closedCount)

        client.shutdown()
    }
}
