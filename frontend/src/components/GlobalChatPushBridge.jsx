"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { isTauriShell } from "@/config/constants";
import {
  deliverDesktopNotification,
  PUSH_TOGGLE_EVENT,
  readSavedPushEnabled,
} from "@/modules/module_06_omnichannel_chat/hooks/useChatPushNotifications";

/**
 * Cầu nối WebSocket chạy ngầm toàn cục:
 * - Khi người dùng đang ở màn hình khác (không phải /chat) hoặc đã ẩn app Desktop xuống khay hệ thống (System Tray),
 *   vẫn duy trì lắng nghe tin nhắn & thông báo mới từ Quản lý Chat Page và bắn Windows Native Notification / Browser Notification.
 * - Khi đang đứng ở /chat, component này tự nhường để Module 6 xử lý trực tiếp (không bắn trùng 2 lần).
 */
export default function GlobalChatPushBridge() {
  const pathname = usePathname();
  const router = useRouter();
  const [pushEnabled, setPushEnabled] = useState(false);
  const seenKeysRef = useRef(new Set());

  const isOnChatRoute = Boolean(pathname && (pathname === "/chat" || pathname.startsWith("/chat/")));

  useEffect(() => {
    setPushEnabled(readSavedPushEnabled());

    const handleToggle = (ev) => {
      if (typeof ev?.detail?.enabled === "boolean") {
        setPushEnabled(ev.detail.enabled);
      } else {
        setPushEnabled(readSavedPushEnabled());
      }
    };
    const handleStorage = () => setPushEnabled(readSavedPushEnabled());

    window.addEventListener(PUSH_TOGGLE_EVENT, handleToggle);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener(PUSH_TOGGLE_EVENT, handleToggle);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  useEffect(() => {
    if (isOnChatRoute || !pushEnabled) return undefined;

    let destroyed = false;

    const markSeen = (key) => {
      if (!key) return false;
      const set = seenKeysRef.current;
      if (set.has(key)) return true;
      set.add(key);
      if (set.size > 150) {
        const first = set.values().next().value;
        set.delete(first);
      }
      return false;
    };

    const handleWsMessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === "message" && payload.data) {
          const msg = payload.data;
          if (msg.direction === "outbound") return;
          const dedupeKey = `msg_${msg.facebook_message_id || msg.id || `${msg.page_id}_${msg.sender_id}_${msg.created_at}`}`;
          if (markSeen(dedupeKey)) return;

          const senderName = msg.sender_name || "Khách hàng";
          const pageName = payload.page_name || msg.page_name || "";
          const rawText = (msg.text || "").trim();
          let bodyText = rawText || "Đã gửi một tệp đính kèm";
          if (/^\[sticker\]/i.test(rawText) || (/^\[image\]/i.test(rawText) && /t39\.1997-6|\/stickers?\//i.test(rawText))) {
            bodyText = "Đã gửi một nhãn dán";
          } else if (/^\[image\]/i.test(rawText)) bodyText = "Đã gửi một hình ảnh";
          else if (/^\[video\]/i.test(rawText)) bodyText = "Đã gửi một video";
          else if (/^\[audio\]/i.test(rawText)) bodyText = "Đã gửi một đoạn ghi âm";
          else if (/^\[(file|attachment)\]/i.test(rawText)) bodyText = "Đã gửi một tệp đính kèm";

          deliverDesktopNotification({
            title: pageName ? `${senderName} · ${pageName}` : senderName,
            body: bodyText,
            tag: dedupeKey,
            icon: "/icon.svg",
            playSound: true,
            onClick: () => router.push("/chat"),
          });
        } else if (payload.type === "notification" && payload.data) {
          const n = payload.data;
          if (n.unread === false || n.is_replied || n.my_reaction) return;
          const dedupeKey = `notif_${n.facebook_notification_id || n.id || `${n.page_id}_${n.created_time}`}`;
          if (markSeen(dedupeKey)) return;

          const title = n.page_name || payload.page_name || "Quản lý Chat Page";
          const actor = n.from_user_name || n.sender_name || "Khách hàng";
          const bodyText = (n.title || n.content || n.message || "").trim() || `${actor} vừa tương tác với bài viết`;
          deliverDesktopNotification({
            title,
            body: bodyText,
            tag: `fb-notif-${n.id || dedupeKey}`,
            icon: "/icon.svg",
            playSound: true,
            onClick: () => router.push("/chat"),
          });
        }
      } catch {
        /* ignore malformed ws frame */
      }
    };

    const connectSocket = (url) => {
      let ws = null;
      let pingTimer = null;
      let retryTimer = null;

      const open = () => {
        if (destroyed) return;
        try {
          ws = new WebSocket(url);
          ws.onopen = () => {
            pingTimer = setInterval(() => {
              if (ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: "ping" }));
              }
            }, 25000);
          };
          ws.onmessage = handleWsMessage;
          ws.onclose = () => {
            clearInterval(pingTimer);
            if (!destroyed) {
              retryTimer = setTimeout(open, 4000);
            }
          };
          ws.onerror = () => {
            if (ws) ws.close();
          };
        } catch {
          if (!destroyed) {
            retryTimer = setTimeout(open, 5000);
          }
        }
      };

      open();
      return () => {
        clearInterval(pingTimer);
        clearTimeout(retryTimer);
        if (ws) ws.close();
      };
    };

    const inTauri = isTauriShell();
    const host = inTauri ? "127.0.0.1" : window.location.hostname;
    const proto = inTauri ? "ws:" : window.location.protocol === "https:" ? "wss:" : "ws:";
    const localWsUrl = `${proto}//${host}:28129/api/facebook/ws/all`;

    const publicBase = (process.env.NEXT_PUBLIC_MEDIA_BASE_URL || "https://adagroupservice.com")
      .trim()
      .replace(/\/+$/, "");
    const remoteWsUrl = `${publicBase.replace(/^http/, "ws")}/api/facebook/ws/all`;

    const cleanups = [connectSocket(localWsUrl)];
    if (remoteWsUrl !== localWsUrl) {
      cleanups.push(connectSocket(remoteWsUrl));
    }

    return () => {
      destroyed = true;
      cleanups.forEach((fn) => fn());
    };
  }, [isOnChatRoute, pushEnabled, router]);

  return null;
}
