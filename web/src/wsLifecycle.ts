import { buildWebSocketProtocols, buildWebSocketUrl } from "./protocol";

export const DEFAULT_RECONNECT_DELAYS_MS = [1000, 2000, 4000] as const;
export const AUTH_EXPIRED_CLOSE_REASON = "AUTH_EXPIRED" as const;
export const AUTH_INVALID_CLOSE_REASON = "AUTH_INVALID" as const;
export const AUTH_REFRESH_ENDPOINT = "/api/auth/refresh" as const;
export const AUTH_EXPIRED_USER_MESSAGE =
  "Your session expired. Please sign in again to continue.";
export const AUTH_INVALID_USER_MESSAGE =
  "A valid session token is required to connect.";

export const WS_READY_STATE_CONNECTING = 0;
export const WS_READY_STATE_OPEN = 1;

export interface MutableRef<T> {
  current: T;
}

export interface WebSocketLike {
  readonly readyState: number;
  binaryType: BinaryType;
  onopen: ((ev: Event) => unknown) | null;
  onmessage: ((ev: MessageEvent) => unknown) | null;
  onerror: ((ev: Event) => unknown) | null;
  onclose: ((ev: CloseEvent) => unknown) | null;
  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void;
  close(code?: number, reason?: string): void;
}

export interface ReconnectingState {
  active: boolean;
  attempt: number;
  maxAttempts: number;
}

export interface WsLifecycleRefs {
  wsRef: MutableRef<WebSocketLike | null>;
  connectionGenRef: MutableRef<number>;
  intentionalStopRef: MutableRef<boolean>;
  reconnectAttemptRef: MutableRef<number>;
  reconnectTimerRef: MutableRef<number | null>;
  authTokenRef: MutableRef<string | null>;
}

export interface WsLifecycleCallbacks {
  checkMicAvailability: () => Promise<boolean>;
  isSessionActive: () => boolean;
  onOpen: (micAvailable: boolean) => void;
  onTextMessage: (data: string) => void;
  onBinaryMessage: (data: ArrayBuffer) => void;
  onErrorText: (message: string | null) => void;
  onConnectionErrorText: () => string;
  onReconnectFailedText: () => string;
  onAuthExpiredText?: () => string;
  onAuthRequired?: (reason: string) => void;
  onAuthTokenChange?: (token: string | null) => void;
  onConnectingChange: (connecting: boolean) => void;
  onClearTransientUi: () => void;
  onStopAudioPipeline: () => void;
  onSessionActiveChange: (active: boolean) => void;
  onStatusChange: (status: "paused" | "disconnected") => void;
  onReconnectingChange: (state: ReconnectingState) => void;
}

export interface WsLifecycleOptions {
  refs: WsLifecycleRefs;
  callbacks: WsLifecycleCallbacks;
  reconnectDelaysMs?: readonly number[];
  buildUrl?: () => string;
  createWebSocket?: (url: string, protocols?: string[]) => WebSocketLike;
  fetchFn?: typeof fetch;
  refreshEndpoint?: string;
  setTimeoutFn?: (cb: () => void, ms: number) => number;
  clearTimeoutFn?: (id: number) => void;
}

export class WsLifecycleController {
  private readonly refs: WsLifecycleRefs;
  private readonly callbacks: WsLifecycleCallbacks;
  private readonly reconnectDelaysMs: readonly number[];
  private readonly buildUrl: () => string;
  private readonly createWebSocket: (url: string, protocols?: string[]) => WebSocketLike;
  private readonly fetchFn: typeof fetch;
  private readonly refreshEndpoint: string;
  private readonly setTimeoutFn: (cb: () => void, ms: number) => number;
  private readonly clearTimeoutFn: (id: number) => void;
  private authRefreshAttempted = false;
  private refreshInFlight = false;
  private disposed = false;

  constructor(options: WsLifecycleOptions) {
    this.refs = options.refs;
    this.callbacks = options.callbacks;
    this.reconnectDelaysMs = options.reconnectDelaysMs ?? DEFAULT_RECONNECT_DELAYS_MS;
    this.buildUrl = options.buildUrl ?? (() => buildWebSocketUrl());
    this.createWebSocket =
      options.createWebSocket ??
      ((url, protocols) =>
        protocols ? new WebSocket(url, protocols) : new WebSocket(url));
    this.fetchFn = options.fetchFn ?? ((input, init) => fetch(input, init));
    this.refreshEndpoint = options.refreshEndpoint ?? AUTH_REFRESH_ENDPOINT;
    this.setTimeoutFn = options.setTimeoutFn ?? ((cb, ms) => window.setTimeout(cb, ms));
    this.clearTimeoutFn = options.clearTimeoutFn ?? ((id) => window.clearTimeout(id));
  }

  public clearReconnectTimer(): void {
    if (this.refs.reconnectTimerRef.current !== null) {
      this.clearTimeoutFn(this.refs.reconnectTimerRef.current);
      this.refs.reconnectTimerRef.current = null;
    }
  }

  public markSessionReady(): void {
    this.refs.reconnectAttemptRef.current = 0;
    this.authRefreshAttempted = false;
  }

  public markStopped(): void {
    this.refs.intentionalStopRef.current = true;
    this.refs.connectionGenRef.current += 1;
    this.authRefreshAttempted = false;
    this.refreshInFlight = false;
    this.clearReconnectTimer();
  }

  public stop(): void {
    this.markStopped();
    const activeWs = this.refs.wsRef.current;
    this.refs.wsRef.current = null;
    if (activeWs) {
      activeWs.close();
    }
  }

  public dispose(): void {
    this.disposed = true;
    this.stop();
  }

  public async connectAndStart(isReconnect = false): Promise<void> {
    if (this.disposed) return;

    const existing = this.refs.wsRef.current;
    if (
      !isReconnect &&
      existing &&
      (existing.readyState === WS_READY_STATE_OPEN ||
        existing.readyState === WS_READY_STATE_CONNECTING)
    ) {
      return;
    }

    if (!isReconnect) {
      this.refs.intentionalStopRef.current = false;
      this.refs.reconnectAttemptRef.current = 0;
      this.authRefreshAttempted = false;
      this.refreshInFlight = false;
      this.clearReconnectTimer();
      this.callbacks.onErrorText(null);
    }

    this.refs.connectionGenRef.current += 1;
    const myGen = this.refs.connectionGenRef.current;

    if (isReconnect && existing) {
      this.refs.wsRef.current = null;
      existing.close();
    }

    this.callbacks.onConnectingChange(true);
    const micAvailable = await this.callbacks.checkMicAvailability();

    if (
      this.disposed ||
      this.refs.connectionGenRef.current !== myGen ||
      this.refs.intentionalStopRef.current
    ) {
      return;
    }

    const currentAfterAwait = this.refs.wsRef.current;
    if (
      !isReconnect &&
      currentAfterAwait &&
      (currentAfterAwait.readyState === WS_READY_STATE_OPEN ||
        currentAfterAwait.readyState === WS_READY_STATE_CONNECTING)
    ) {
      return;
    }

    const wsUrl = this.buildUrl();
    const protocols = buildWebSocketProtocols(this.refs.authTokenRef.current);
    const ws = this.createWebSocket(wsUrl, protocols);
    ws.binaryType = "arraybuffer";
    this.refs.wsRef.current = ws;

    const isCurrentSocket = (): boolean =>
      !this.disposed &&
      this.refs.wsRef.current === ws &&
      this.refs.connectionGenRef.current === myGen;

    ws.onopen = () => {
      if (!isCurrentSocket()) return;
      this.authRefreshAttempted = false;
      this.callbacks.onOpen(micAvailable);
    };

    ws.onmessage = (event) => {
      if (!isCurrentSocket()) return;
      if (typeof event.data === "string") {
        this.callbacks.onTextMessage(event.data);
      } else if (event.data instanceof ArrayBuffer) {
        this.callbacks.onBinaryMessage(event.data);
      }
    };

    ws.onerror = () => {
      if (!isCurrentSocket()) return;
      this.callbacks.onConnectingChange(false);
      if (!this.callbacks.isSessionActive()) {
        this.callbacks.onErrorText(this.callbacks.onConnectionErrorText());
      }
    };

    ws.onclose = (event) => {
      if (!isCurrentSocket()) return;

      this.callbacks.onConnectingChange(false);
      this.refs.wsRef.current = null;
      this.callbacks.onClearTransientUi();
      this.callbacks.onStopAudioPipeline();

      const closeCode =
        event && typeof event.code === "number" ? event.code : 0;
      const closeReason =
        event && typeof event.reason === "string" ? event.reason : "";

      if (
        !this.refs.intentionalStopRef.current &&
        closeCode === 1008 &&
        closeReason === AUTH_INVALID_CLOSE_REASON
      ) {
        this.failAuthRequired(AUTH_INVALID_CLOSE_REASON);
        return;
      }

      if (
        !this.refs.intentionalStopRef.current &&
        closeReason === AUTH_EXPIRED_CLOSE_REASON
      ) {
        if (!this.refs.authTokenRef.current?.trim()) {
          this.failAuthRequired(AUTH_EXPIRED_CLOSE_REASON);
          return;
        }
        void this.handleAuthExpiredClose(myGen);
        return;
      }

      if (!this.refs.intentionalStopRef.current && this.callbacks.isSessionActive()) {
        const attemptIdx = this.refs.reconnectAttemptRef.current;
        if (attemptIdx < this.reconnectDelaysMs.length) {
          const delayMs = this.reconnectDelaysMs[attemptIdx];
          this.refs.reconnectAttemptRef.current = attemptIdx + 1;
          this.callbacks.onStatusChange("paused");
          this.callbacks.onReconnectingChange({
            active: true,
            attempt: attemptIdx + 1,
            maxAttempts: this.reconnectDelaysMs.length,
          });
          this.clearReconnectTimer();
          this.refs.reconnectTimerRef.current = this.setTimeoutFn(() => {
            this.refs.reconnectTimerRef.current = null;
            if (this.disposed || this.refs.intentionalStopRef.current) return;
            void this.connectAndStart(true);
          }, delayMs);
          return;
        }

        this.callbacks.onReconnectingChange({
          active: false,
          attempt: this.reconnectDelaysMs.length,
          maxAttempts: this.reconnectDelaysMs.length,
        });
        this.callbacks.onStatusChange("paused");
        this.callbacks.onErrorText(this.callbacks.onReconnectFailedText());
        return;
      }

      this.callbacks.onReconnectingChange({
        active: false,
        attempt: 0,
        maxAttempts: this.reconnectDelaysMs.length,
      });
      this.callbacks.onSessionActiveChange(false);
      this.callbacks.onStatusChange("disconnected");
    };
  }

  private failAuthRequired(reason: string): void {
    this.refs.authTokenRef.current = null;
    this.callbacks.onAuthTokenChange?.(null);
    this.callbacks.onReconnectingChange({
      active: false,
      attempt: 0,
      maxAttempts: this.reconnectDelaysMs.length,
    });
    this.callbacks.onSessionActiveChange(false);
    this.callbacks.onStatusChange("disconnected");
    const message =
      reason === AUTH_INVALID_CLOSE_REASON
        ? AUTH_INVALID_USER_MESSAGE
        : (this.callbacks.onAuthExpiredText?.() ?? AUTH_EXPIRED_USER_MESSAGE);
    this.callbacks.onErrorText(message);
    this.callbacks.onAuthRequired?.(reason);
  }

  private async handleAuthExpiredClose(closedGen: number): Promise<void> {
    const existingToken = this.refs.authTokenRef.current?.trim() ?? "";
    if (!existingToken || this.authRefreshAttempted || this.refreshInFlight) {
      this.failAuthRequired(AUTH_EXPIRED_CLOSE_REASON);
      return;
    }

    this.authRefreshAttempted = true;
    this.refreshInFlight = true;
    try {
      const response = await this.fetchFn(this.refreshEndpoint, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${existingToken}`,
          "Content-Type": "application/json",
        },
      });

      if (
        this.disposed ||
        this.refs.connectionGenRef.current !== closedGen ||
        this.refs.intentionalStopRef.current
      ) {
        return;
      }

      if (!response.ok) {
        this.failAuthRequired(AUTH_EXPIRED_CLOSE_REASON);
        return;
      }

      const payload = (await response.json()) as { token?: unknown };
      const refreshed =
        typeof payload?.token === "string" ? payload.token.trim() : "";
      if (!refreshed) {
        this.failAuthRequired(AUTH_EXPIRED_CLOSE_REASON);
        return;
      }

      this.refs.authTokenRef.current = refreshed;
      this.callbacks.onAuthTokenChange?.(refreshed);
      this.callbacks.onErrorText(null);
      await this.connectAndStart(true);
    } catch {
      if (
        this.disposed ||
        this.refs.connectionGenRef.current !== closedGen ||
        this.refs.intentionalStopRef.current
      ) {
        return;
      }
      this.failAuthRequired(AUTH_EXPIRED_CLOSE_REASON);
    } finally {
      this.refreshInFlight = false;
    }
  }
}
