"use client";
import { useEffect, useRef } from "react";
import api from "@/services/api";
import { getAccessToken } from "@/services/authTokens.mjs";
import { connectChatSocket, resolveWebhookRelayWsUrl } from "@/services/chatWs.mjs";
function extractPageIds(res) {
  const list = Array.isArray(res) ? res : (res?.pages || res?.items || []);
  return Array.from(new Set(list.map((p) => String(p?.page_id || "").trim()).filter(Boolean)));
}
export default function WebhookRelayBridge({ adminUrl }) {
  const socketRef = useRef(null);
  const lastSignatureRef = useRef("");
  useEffect(() => {
    let disposed = false;
    const syncSubscriptions = async (force = false) => {
      const ws = socketRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      try {
        const res = await api.get("/api/facebook/pages", { fresh: true });
        if (disposed || ws.readyState !== WebSocket.OPEN) return;
        const pageIds = extractPageIds(res);
        const signature = pageIds.join(",");
        if (!force && signature === lastSignatureRef.current) return;
        lastSignatureRef.current = signature;
        ws.send(JSON.stringify({
          type: "subscribe",
          page_ids: pageIds,
        }));
      } catch {
      }
    };
    const closeSocket = connectChatSocket({
      url: resolveWebhookRelayWsUrl(adminUrl),
      retryDelayMs: 5000,
      onOpen: (ws) => {
        socketRef.current = ws;
        lastSignatureRef.current = "";
        const token = getAccessToken();
        ws.send(JSON.stringify({
          type: "subscribe",
          ...(token ? { token } : {}),
          page_ids: [],
        }));
        void syncSubscriptions(true);
      },
      onOpenChange: (open) => {
        if (!open) socketRef.current = null;
      },
      onMessage: (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg?.type === "fb_webhook_event" && msg.payload) {
            void api.post("/api/facebook/webhook", msg.payload).catch(() => {});
          }
        } catch {
        }
      },
    });
    const onFocus = () => void syncSubscriptions(false);
    const interval = setInterval(() => void syncSubscriptions(false), 60000);
    window.addEventListener("focus", onFocus);
    return () => {
      disposed = true;
      clearInterval(interval);
      window.removeEventListener("focus", onFocus);
      socketRef.current = null;
      closeSocket();
    };
  }, [adminUrl]);
  return null;
}