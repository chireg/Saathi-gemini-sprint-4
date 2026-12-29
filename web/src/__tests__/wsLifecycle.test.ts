import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildWebSocketProtocols, buildWebSocketUrl } from "../protocol";
import {
  AUTH_EXPIRED_CLOSE_REASON,
  AUTH_EXPIRED_USER_MESSAGE,
  AUTH_INVALID_CLOSE_REASON,
  AUTH_INVALID_USER_MESSAGE,
  AUTH_REFRESH_ENDPOINT,
  WS_READY_STATE_CONNECTING,
  WS_READY_STATE_OPEN,
  WsLifecycleController,
  type ReconnectingState,
  type WebSocketLike,
  type WsLifecycleRefs,
} from "../wsLifecycle";

class FakeWebSocket implements WebSocketLike {
  public readonly url: string;
  public readonly protocols: string[] | undefined;
  public readyState: number = WS_READY_STATE_CONNECTING;
  public binaryType: BinaryType = "blob";
  public onopen: ((ev: Event) => unknown) | null = null;
  public onmessage: ((ev: MessageEvent) => unknown) | null = null;
  public onerror: ((ev: Event) => unknown) | null = null;
  public onclose: ((ev: CloseEvent) => unknown) | null = null;
  public sent: Array<string | ArrayBufferLike | Blob | ArrayBufferView> = [];
  public closeCalls = 0;

  constructor(url: string, protocols?: string[]) {
    this.url = url;
    this.protocols = protocols;
  }

  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void {
    this.sent.push(data);
  }

  close(): void {
    this.closeCalls += 1;
    this.readyState = 3;
  }

  triggerOpen(): void {
    this.readyState = WS_READY_STATE_OPEN;
    this.onopen?.(new Event("open"));
  }

  triggerText(data: string): void {
    this.onmessage?.(new MessageEvent("message", { data }));
  }

  triggerBinary(data: ArrayBuffer): void {
    this.onmessage?.(new MessageEvent("message", { data }));
  }

  triggerError(): void {
    this.onerror?.(new Event("error"));
  }

  triggerClose(code = 1006, reason = ""): void {
    this.readyState = 3;
    this.onclose?.({ code, reason, wasClean: code === 1000 } as CloseEvent);
  }
}

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (err: unknown) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (err: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function createHarness(options?: {
  initialToken?: string | null;
  checkMic?: () => Promise<boolean>;
  fetchFn?: typeof fetch;
}) {
  const sockets: FakeWebSocket[] = [];
  let sessionActive = false;
  let status: "listening" | "paused" | "disconnected" = "disconnected";
  let errorText: string | null = null;
  let isConnecting = false;
  let reconnecting: ReconnectingState = { active: false, attempt: 0, maxAttempts: 3 };
  let timersScheduled = 0;

  const refs: WsLifecycleRefs = {
    wsRef: { current: null },
    connectionGenRef: { current: 0 },
    intentionalStopRef: { current: false },
    reconnectAttemptRef: { current: 0 },
    reconnectTimerRef: { current: null },
    authTokenRef: { current: options?.initialToken ?? null },
  };

  const spies = {
    onOpen: vi.fn(),
    onTextMessage: vi.fn(),
    onBinaryMessage: vi.fn(),
    onErrorText: vi.fn((msg: string | null) => {
      errorText = msg;
    }),
    onAuthRequired: vi.fn(),
    onAuthTokenChange: vi.fn(),
    onConnectingChange: vi.fn((c: boolean) => {
      isConnecting = c;
    }),
    onClearTransientUi: vi.fn(),
    onStopAudioPipeline: vi.fn(),
    onSessionActiveChange: vi.fn((active: boolean) => {
      sessionActive = active;
    }),
    onStatusChange: vi.fn((next: "paused" | "disconnected") => {
      status = next;
    }),
    onReconnectingChange: vi.fn((state: ReconnectingState) => {
      reconnecting = state;
    }),
  };

  const controller = new WsLifecycleController({
    refs,
    buildUrl: () => "wss://saathi.example.test/ws",
    createWebSocket: (url, protocols) => {
      const ws = new FakeWebSocket(url, protocols);
      sockets.push(ws);
      return ws;
    },
    fetchFn: options?.fetchFn ?? vi.fn(),
    setTimeoutFn: (cb, ms) => {
      timersScheduled += 1;
      return window.setTimeout(cb, ms);
    },
    clearTimeoutFn: (id) => window.clearTimeout(id),
    callbacks: {
      checkMicAvailability: options?.checkMic ?? (async () => true),
      isSessionActive: () => sessionActive,
      onOpen: spies.onOpen,
      onTextMessage: spies.onTextMessage,
      onBinaryMessage: spies.onBinaryMessage,
      onErrorText: spies.onErrorText,
      onAuthRequired: spies.onAuthRequired,
      onAuthTokenChange: spies.onAuthTokenChange,
      onConnectionErrorText: () => "Connection failed",
      onReconnectFailedText: () => "Reconnect failed",
      onConnectingChange: spies.onConnectingChange,
      onClearTransientUi: spies.onClearTransientUi,
      onStopAudioPipeline: spies.onStopAudioPipeline,
      onSessionActiveChange: spies.onSessionActiveChange,
      onStatusChange: spies.onStatusChange,
      onReconnectingChange: spies.onReconnectingChange,
    },
  });

  const resetSpies = () => {
    Object.values(spies).forEach((fn) => fn.mockClear());
  };

  return {
    controller,
    refs,
    sockets,
    spies,
    resetSpies,
    getState: () => ({
      sessionActive,
      status,
      errorText,
      isConnecting,
      reconnecting,
      timersScheduled,
    }),
    setSessionActive: (active: boolean) => {
      sessionActive = active;
      if (active) status = "listening";
    },
  };
}

describe("protocol WebSocket auth helpers", () => {
  it("builds Sec-WebSocket-Protocol bearer entry and omits empty/null tokens", () => {
    expect(buildWebSocketProtocols("tok123")).toEqual(["saathi.bearer.tok123"]);
    expect(buildWebSocketProtocols("  tok123  ")).toEqual(["saathi.bearer.tok123"]);
    expect(buildWebSocketProtocols(null)).toBeUndefined();
    expect(buildWebSocketProtocols(undefined)).toBeUndefined();
    expect(buildWebSocketProtocols("")).toBeUndefined();
    expect(buildWebSocketProtocols("   ")).toBeUndefined();
  });

  it("builds plain /ws URL without query-string credentials", () => {
    expect(buildWebSocketUrl({ protocol: "https:", host: "saathi.app" })).toBe(
      "wss://saathi.app/ws"
    );
    expect(buildWebSocketUrl({ protocol: "http:", host: "localhost:5173" })).toBe(
      "ws://localhost:5173/ws"
    );
    expect(buildWebSocketUrl({ protocol: "https:", host: "saathi.app" })).not.toContain("?");
  });
});

describe("WsLifecycleController (Finding #11 & Finding #9)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("deduplicates overlapping connectAndStart calls during async checkMicAvailability", async () => {
    const firstMic = createDeferred<boolean>();
    const secondMic = createDeferred<boolean>();
    let callCount = 0;

    const h = createHarness({
      checkMic: () => {
        callCount += 1;
        return callCount === 1 ? firstMic.promise : secondMic.promise;
      },
    });

    const p1 = h.controller.connectAndStart(false);
    const p2 = h.controller.connectAndStart(false);

    // Resolve out of order: first call is stale and must NOT open a socket.
    secondMic.resolve(true);
    await p2;
    expect(h.sockets).toHaveLength(1);
    expect(h.refs.wsRef.current).toBe(h.sockets[0]);

    firstMic.resolve(false);
    await p1;
    expect(h.sockets).toHaveLength(1);
    expect(h.refs.wsRef.current).toBe(h.sockets[0]);
  });

  it("does not open a socket when stop() runs while checkMicAvailability is pending", async () => {
    const micDeferred = createDeferred<boolean>();
    const h = createHarness({
      checkMic: () => micDeferred.promise,
    });

    const connectPromise = h.controller.connectAndStart(false);
    h.controller.stop();
    micDeferred.resolve(true);
    await connectPromise;

    expect(h.sockets).toHaveLength(0);
    expect(h.refs.wsRef.current).toBeNull();
    expect(h.refs.intentionalStopRef.current).toBe(true);
  });

  it("guards both CONNECTING and OPEN sockets against overlapping non-reconnect starts", async () => {
    const checkMic = vi.fn(async () => true);
    const h = createHarness({ checkMic });

    await h.controller.connectAndStart(false);
    expect(h.sockets).toHaveLength(1);
    expect(h.sockets[0].readyState).toBe(WS_READY_STATE_CONNECTING);
    const genAfterConnect = h.refs.connectionGenRef.current;

    // While CONNECTING: ignored
    await h.controller.connectAndStart(false);
    expect(h.sockets).toHaveLength(1);
    expect(checkMic).toHaveBeenCalledTimes(1);
    expect(h.refs.connectionGenRef.current).toBe(genAfterConnect);

    // While OPEN: ignored
    h.sockets[0].triggerOpen();
    expect(h.sockets[0].readyState).toBe(WS_READY_STATE_OPEN);
    await h.controller.connectAndStart(false);
    expect(h.sockets).toHaveLength(1);
    expect(checkMic).toHaveBeenCalledTimes(1);
    expect(h.refs.connectionGenRef.current).toBe(genAfterConnect);
  });

  it("ignores stale ws1 callbacks after ws2 becomes active", async () => {
    const h = createHarness({ initialToken: "tok1" });

    await h.controller.connectAndStart(false);
    const ws1 = h.sockets[0];
    ws1.triggerOpen();
    h.setSessionActive(true);
    expect(ws1.protocols).toEqual(["saathi.bearer.tok1"]);

    // Force reconnect so ws2 supersedes ws1.
    await h.controller.connectAndStart(true);
    const ws2 = h.sockets[1];
    expect(ws1.closeCalls).toBe(1);
    expect(h.refs.wsRef.current).toBe(ws2);
    ws2.triggerOpen();

    h.resetSpies();
    const timersBefore = h.getState().timersScheduled;

    // Fire every stale callback on ws1.
    ws1.triggerOpen();
    ws1.triggerText('{"type":"clear_highlight","reason":"stale","screenRev":1,"guidanceRev":1,"playbackGen":1}');
    ws1.triggerBinary(new ArrayBuffer(8));
    ws1.triggerError();
    ws1.triggerClose(1006, "network_drop");

    expect(h.spies.onOpen).not.toHaveBeenCalled();
    expect(h.spies.onTextMessage).not.toHaveBeenCalled();
    expect(h.spies.onBinaryMessage).not.toHaveBeenCalled();
    expect(h.spies.onErrorText).not.toHaveBeenCalled();
    expect(h.spies.onConnectingChange).not.toHaveBeenCalled();
    expect(h.spies.onClearTransientUi).not.toHaveBeenCalled();
    expect(h.spies.onStopAudioPipeline).not.toHaveBeenCalled();
    expect(h.spies.onSessionActiveChange).not.toHaveBeenCalled();
    expect(h.spies.onStatusChange).not.toHaveBeenCalled();
    expect(h.spies.onReconnectingChange).not.toHaveBeenCalled();
    expect(h.getState().timersScheduled).toBe(timersBefore);
    expect(h.refs.wsRef.current).toBe(ws2);
    expect(h.getState().sessionActive).toBe(true);
  });

  it("ignores stale ws1 callbacks after stop()", async () => {
    const h = createHarness();

    await h.controller.connectAndStart(false);
    const ws1 = h.sockets[0];
    ws1.triggerOpen();
    h.setSessionActive(true);

    h.controller.stop();
    h.resetSpies();
    const timersBefore = h.getState().timersScheduled;

    ws1.triggerText('{"type":"hint"}');
    ws1.triggerBinary(new ArrayBuffer(4));
    ws1.triggerError();
    ws1.triggerClose(1006, "");

    expect(h.spies.onTextMessage).not.toHaveBeenCalled();
    expect(h.spies.onBinaryMessage).not.toHaveBeenCalled();
    expect(h.spies.onErrorText).not.toHaveBeenCalled();
    expect(h.spies.onClearTransientUi).not.toHaveBeenCalled();
    expect(h.spies.onStopAudioPipeline).not.toHaveBeenCalled();
    expect(h.spies.onReconnectingChange).not.toHaveBeenCalled();
    expect(h.getState().timersScheduled).toBe(timersBefore);
  });

  it("handles AUTH_EXPIRED with a single /api/auth/refresh and reconnects using the refreshed token", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ token: "refreshed-tok-456" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    const h = createHarness({
      initialToken: "expired-tok-123",
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await h.controller.connectAndStart(false);
    const ws1 = h.sockets[0];
    expect(ws1.protocols).toEqual(["saathi.bearer.expired-tok-123"]);
    expect(ws1.url).not.toContain("expired-tok-123");

    ws1.triggerClose(1008, AUTH_EXPIRED_CLOSE_REASON);
    await vi.runAllTimersAsync();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(AUTH_REFRESH_ENDPOINT, {
      method: "POST",
      headers: {
        Authorization: "Bearer expired-tok-123",
        "Content-Type": "application/json",
      },
    });
    expect(h.refs.authTokenRef.current).toBe("refreshed-tok-456");
    expect(h.spies.onAuthTokenChange).toHaveBeenCalledWith("refreshed-tok-456");
    expect(h.sockets).toHaveLength(2);
    expect(h.sockets[1].protocols).toEqual(["saathi.bearer.refreshed-tok-456"]);
    expect(h.getState().errorText).toBeNull();

    // If the refreshed socket ALSO immediately closes with AUTH_EXPIRED before opening,
    // we must NOT loop /api/auth/refresh a second time.
    h.sockets[1].triggerClose(1008, AUTH_EXPIRED_CLOSE_REASON);
    await vi.runAllTimersAsync();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(h.refs.authTokenRef.current).toBeNull();
    expect(h.spies.onAuthTokenChange).toHaveBeenCalledWith(null);
    expect(h.spies.onAuthRequired).toHaveBeenCalledWith(AUTH_EXPIRED_CLOSE_REASON);
    expect(h.getState().sessionActive).toBe(false);
    expect(h.getState().status).toBe("disconnected");
    expect(h.getState().errorText).toBe(AUTH_EXPIRED_USER_MESSAGE);
  });

  it("shows a friendly re-auth error when /api/auth/refresh fails", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ error: "AUTH_EXPIRED" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      })
    );

    const h = createHarness({
      initialToken: "expired-tok-123",
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await h.controller.connectAndStart(false);
    h.setSessionActive(true);
    const timersBefore = h.getState().timersScheduled;

    h.sockets[0].triggerClose(1008, AUTH_EXPIRED_CLOSE_REASON);
    await vi.runAllTimersAsync();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(h.sockets).toHaveLength(1);
    expect(h.refs.authTokenRef.current).toBeNull();
    expect(h.getState().sessionActive).toBe(false);
    expect(h.getState().status).toBe("disconnected");
    expect(h.getState().errorText).toBe(AUTH_EXPIRED_USER_MESSAGE);
    expect(h.getState().timersScheduled).toBe(timersBefore);
  });

  it("ignores an in-flight /api/auth/refresh response if stop() was called", async () => {
    const refreshDeferred = createDeferred<Response>();
    const fetchMock = vi.fn(() => refreshDeferred.promise);

    const h = createHarness({
      initialToken: "expired-tok-123",
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await h.controller.connectAndStart(false);
    h.sockets[0].triggerClose(1008, AUTH_EXPIRED_CLOSE_REASON);
    await Promise.resolve();

    // User stops before refresh finishes.
    h.controller.stop();
    refreshDeferred.resolve(
      new Response(JSON.stringify({ token: "late-token" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    await vi.runAllTimersAsync();

    expect(h.sockets).toHaveLength(1);
    expect(h.refs.wsRef.current).toBeNull();
    expect(h.refs.authTokenRef.current).not.toBe("late-token");
  });

  it("stops reconnecting and fires onAuthRequired on 1008 AUTH_INVALID", async () => {
    const fetchMock = vi.fn();
    const h = createHarness({
      initialToken: "bad-tok-999",
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await h.controller.connectAndStart(false);
    h.setSessionActive(true);
    const timersBefore = h.getState().timersScheduled;

    h.sockets[0].triggerClose(1008, AUTH_INVALID_CLOSE_REASON);
    await vi.runAllTimersAsync();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(h.sockets).toHaveLength(1);
    expect(h.refs.authTokenRef.current).toBeNull();
    expect(h.spies.onAuthTokenChange).toHaveBeenCalledWith(null);
    expect(h.spies.onAuthRequired).toHaveBeenCalledWith(AUTH_INVALID_CLOSE_REASON);
    expect(h.getState().reconnecting).toEqual({ active: false, attempt: 0, maxAttempts: 3 });
    expect(h.getState().sessionActive).toBe(false);
    expect(h.getState().status).toBe("disconnected");
    expect(h.getState().errorText).toBe(AUTH_INVALID_USER_MESSAGE);
    expect(h.getState().timersScheduled).toBe(timersBefore);
  });

  it("stops reconnecting and fires onAuthRequired on 1008 AUTH_EXPIRED with no token", async () => {
    const fetchMock = vi.fn();
    const h = createHarness({
      initialToken: null,
      fetchFn: fetchMock as unknown as typeof fetch,
    });

    await h.controller.connectAndStart(false);
    h.setSessionActive(true);
    const timersBefore = h.getState().timersScheduled;

    h.sockets[0].triggerClose(1008, AUTH_EXPIRED_CLOSE_REASON);
    await vi.runAllTimersAsync();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(h.sockets).toHaveLength(1);
    expect(h.refs.authTokenRef.current).toBeNull();
    expect(h.spies.onAuthTokenChange).toHaveBeenCalledWith(null);
    expect(h.spies.onAuthRequired).toHaveBeenCalledWith(AUTH_EXPIRED_CLOSE_REASON);
    expect(h.getState().reconnecting).toEqual({ active: false, attempt: 0, maxAttempts: 3 });
    expect(h.getState().sessionActive).toBe(false);
    expect(h.getState().status).toBe("disconnected");
    expect(h.getState().errorText).toBe(AUTH_EXPIRED_USER_MESSAGE);
    expect(h.getState().timersScheduled).toBe(timersBefore);
  });

  it("schedules backoff reconnect on non-auth close while session is active", async () => {
    const h = createHarness();
    await h.controller.connectAndStart(false);
    h.sockets[0].triggerOpen();
    h.setSessionActive(true);

    h.sockets[0].triggerClose(1006, "abnormal");
    expect(h.getState().reconnecting).toEqual({ active: true, attempt: 1, maxAttempts: 3 });
    expect(h.getState().status).toBe("paused");

    await vi.advanceTimersByTimeAsync(1000);
    expect(h.sockets).toHaveLength(2);
  });
});
