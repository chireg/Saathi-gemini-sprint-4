package com.saathi.app.network

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.atomic.AtomicBoolean

enum class NetworkTransport {
    NONE,
    WIFI,
    CELLULAR,
    ETHERNET,
    OTHER,
}

data class NetworkState(
    val isOnline: Boolean,
    val transport: NetworkTransport,
    val isMetered: Boolean = false,
) {
    companion object {
        val OFFLINE = NetworkState(
            isOnline = false,
            transport = NetworkTransport.NONE,
            isMetered = false,
        )
    }
}

/**
 * Monitors real-time Android network connectivity using [ConnectivityManager.NetworkCallback].
 *
 * Detects Wi-Fi loss, Wi-Fi <-> cellular transitions, and offline <-> online changes so
 * [com.saathi.app.audio.SaathiMicrophoneService] can avoid reconnect storms while offline
 * and immediately re-establish connections when transport returns or switches.
 */
class NetworkMonitor(context: Context) {

    private val connectivityManager =
        context.applicationContext.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager

    private val registered = AtomicBoolean(false)
    private val _state = MutableStateFlow(readCurrentNetworkState())
    val state: StateFlow<NetworkState> = _state.asStateFlow()

    @Volatile
    private var onTransportChanged: ((previous: NetworkState, current: NetworkState) -> Unit)? = null

    private val callback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            refreshAndNotify()
        }

        override fun onLost(network: Network) {
            refreshAndNotify()
        }

        override fun onCapabilitiesChanged(network: Network, networkCapabilities: NetworkCapabilities) {
            refreshAndNotify()
        }

        override fun onUnavailable() {
            updateState(NetworkState.OFFLINE)
        }
    }

    fun start(onChanged: ((previous: NetworkState, current: NetworkState) -> Unit)? = null) {
        onTransportChanged = onChanged
        if (!registered.compareAndSet(false, true)) {
            refreshAndNotify()
            return
        }
        val request = NetworkRequest.Builder()
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        try {
            connectivityManager.registerNetworkCallback(request, callback)
        } catch (_: SecurityException) {
            registered.set(false)
        } catch (_: RuntimeException) {
            registered.set(false)
        }
        refreshAndNotify()
    }

    fun stop() {
        onTransportChanged = null
        if (!registered.compareAndSet(true, false)) return
        try {
            connectivityManager.unregisterNetworkCallback(callback)
        } catch (_: IllegalArgumentException) {
            // Callback already unregistered.
        }
    }

    fun readCurrentNetworkState(): NetworkState {
        return try {
            val active = connectivityManager.activeNetwork ?: return NetworkState.OFFLINE
            val caps = connectivityManager.getNetworkCapabilities(active) ?: return NetworkState.OFFLINE
            val hasInternet = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            if (!hasInternet) return NetworkState.OFFLINE

            val transport = when {
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> NetworkTransport.WIFI
                caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> NetworkTransport.CELLULAR
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> NetworkTransport.ETHERNET
                else -> NetworkTransport.OTHER
            }
            val isMetered = !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
            NetworkState(
                isOnline = true,
                transport = transport,
                isMetered = isMetered,
            )
        } catch (_: SecurityException) {
            NetworkState.OFFLINE
        }
    }

    private fun refreshAndNotify() {
        updateState(readCurrentNetworkState())
    }

    private fun updateState(next: NetworkState) {
        val prev = _state.value
        if (prev == next) return
        _state.value = next
        onTransportChanged?.invoke(prev, next)
    }
}
