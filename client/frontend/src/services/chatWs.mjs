import { isTauriShell } from "@/config/constants";
export function resolveChatWsUrl() {
  const explicitWs = (process.env.NEXT_PUBLIC_CHAT_WS_URL || "").trim().replace(/\/+$/, "");
  if (explicitWs) return explicitWs;
  const explicitApi = (process.env.NEXT_PUBLIC_API_URL || "").trim().replace(/\/+$/, "");
  if (explicitApi) return `${explicitApi.replace(/^http/i, "ws")}/api/facebook/ws/all`;
  const inTauri = isTauriShell();
  const host = inTauri
    ? "127.0.0.1"
    : typeof window !== "undefined"
      ? window.location.hostname
      : "127.0.0.1";
  const proto = inTauri
    ? "ws:"
    : typeof window !== "undefined" && window.location.protocol === "https:"
      ? "wss:"
      : "ws:";
  return `${proto}//${host}:28129/api/facebook/ws/all`;
}
export function resolveWebhookRelayWsUrl(fallbackHttpBase = "https://admin.adagroupservice.com") {
  const explicit = (process.env.NEXT_PUBLIC_WEBHOOK_RELAY_URL || "").trim().replace(/\/+$/, "");
  if (explicit) return explicit;
  const base = (
    process.env.NEXT_PUBLIC_AUTH_SERVER_URL ||
    process.env.NEXT_PUBLIC_ADMIN_URL ||
    fallbackHttpBase ||
    "https://admin.adagroupservice.com"
  )
    .trim()
    .replace(/\/+$/, "");
  return `${base.replace(/^http/i, "ws")}/api/facebook/ws/relay`;
}
export function connectChatSocket({
  url = resolveChatWsUrl(),
  getUrl,
  onOpen,
  onMessage,
  onOpenChange,
  onConnectError,
  retryDelayMs = 3000,
  pingIntervalMs = 25000,
}) {
  let destroyed = false;
  let ws = null;
  let pingTimer = null;
  let retryTimer = null;
  const clearTimers = () => {
    clearInterval(pingTimer);
    clearTimeout(retryTimer);
  };
  const connect = () => {
    if (destroyed) return;
    const targetUrl = getUrl ? getUrl() : url;
    if (!targetUrl) {
      retryTimer = setTimeout(connect, retryDelayMs);
      return;
    }
    try {
      ws = new WebSocket(targetUrl);
      ws.onopen = () => {
        onOpenChange?.(true);
        onOpen?.(ws);
        pingTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping" }));
          }
        }, pingIntervalMs);
      };
      ws.onmessage = onMessage;
      ws.onclose = () => {
        onOpenChange?.(false);
        clearTimers();
        if (!destroyed) {
          retryTimer = setTimeout(connect, retryDelayMs);
        }
      };
      ws.onerror = () => {
        if (ws) ws.close();
      };
    } catch (err) {
      onConnectError?.(err, targetUrl);
      if (!destroyed) {
        retryTimer = setTimeout(connect, retryDelayMs);
      }
    }
  };
  connect();
  return () => {
    destroyed = true;
    onOpenChange?.(false);
    clearTimers();
    if (ws) ws.close();
  };
}