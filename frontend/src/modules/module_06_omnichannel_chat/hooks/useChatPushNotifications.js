"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { isTauriShell } from "@/config/constants";
import { toast } from "@/lib/toast";
import { getPushVapidKey, subscribePush, unsubscribePush } from "../service";

export const PUSH_STORAGE_KEY = "fb_chat_push_enabled_v1";
export const PUSH_TOGGLE_EVENT = "fb_chat_push_toggle_changed";

function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

/** Tạo âm thanh chuông thông báo nhẹ bằng Web Audio API (không cần file mp3) */
export function playNotificationSound() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;

    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, now);
    osc.frequency.exponentialRampToValueAtTime(1174.66, now + 0.09);

    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(0.12, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.25);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.26);
    osc.onended = () => ctx.close().catch(() => {});
  } catch {
    /* Trình duyệt chặn autoplay audio trước khi người dùng tương tác */
  }
}

/** Đọc trạng thái bật/tắt đã lưu (Desktop Tauri mặc định bật sẵn kiểu Zalo nếu chưa từng tắt) */
export function readSavedPushEnabled() {
  if (typeof window === "undefined") return false;
  try {
    const raw = localStorage.getItem(PUSH_STORAGE_KEY);
    if (raw === null) return isTauriShell();
    return raw === "1";
  } catch {
    return isTauriShell();
  }
}

/** Bắn thông báo desktop hợp nhất: Tauri Native Windows Toast (khi chạy .exe) hoặc Browser Notification (khi chạy Web) */
export async function deliverDesktopNotification({
  title,
  body,
  tag,
  icon,
  data,
  playSound = true,
  swRegistration = null,
  onClick,
}) {
  if (typeof window === "undefined") return;
  if (playSound) playNotificationSound();

  if (isTauriShell()) {
    try {
      const { isPermissionGranted, requestPermission, sendNotification } = await import(
        "@tauri-apps/plugin-notification"
      );
      let granted = await isPermissionGranted();
      if (!granted) {
        const perm = await requestPermission();
        granted = perm === "granted";
      }
      if (granted) {
        sendNotification({
          title: title || "Quản lý Chat Page",
          body: body || "",
        });
        return;
      }
    } catch (err) {
      console.warn("[Tauri Notification Fallback]", err?.message || err);
    }
  }

  if (!("Notification" in window) || Notification.permission !== "granted") return;

  try {
    const notif = new Notification(title || "Quản lý Chat Page", {
      body: body || "",
      icon: icon || "/icon.svg",
      tag: tag || undefined,
      renotify: Boolean(tag),
    });
    notif.onclick = () => {
      try {
        window.focus();
      } catch {
        /* ignore */
      }
      onClick?.(data || {});
      notif.close();
    };
  } catch {
    if (swRegistration?.showNotification) {
      swRegistration
        .showNotification(title || "Quản lý Chat Page", {
          body: body || "",
          icon: icon || "/icon.svg",
          tag: tag || undefined,
          data: data || {},
        })
        .catch(() => {});
    }
  }
}

export default function useChatPushNotifications({ facebookUserId = null, onNotificationClick } = {}) {
  const [supported, setSupported] = useState(false);
  const [permission, setPermission] = useState("default");
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);

  const swRegRef = useRef(null);
  const enabledRef = useRef(false);
  const permissionRef = useRef("default");
  const clickHandlerRef = useRef(onNotificationClick);

  useEffect(() => {
    clickHandlerRef.current = onNotificationClick;
  }, [onNotificationClick]);

  useEffect(() => {
    enabledRef.current = enabled;
  }, [enabled]);

  useEffect(() => {
    permissionRef.current = permission;
  }, [permission]);

  // Khởi tạo quyền thông báo (hỗ trợ cả Tauri Desktop lẫn Web Browser)
  useEffect(() => {
    if (typeof window === "undefined") return undefined;

    if (isTauriShell()) {
      let cancelled = false;
      setSupported(true);
      (async () => {
        try {
          const { isPermissionGranted } = await import("@tauri-apps/plugin-notification");
          const granted = await isPermissionGranted();
          if (cancelled) return;
          const perm = granted ? "granted" : "default";
          setPermission(perm);
          const saved = readSavedPushEnabled();
          setEnabled(saved && granted);
        } catch {
          if (!cancelled) {
            setPermission("granted");
            setEnabled(readSavedPushEnabled());
          }
        }
      })();
      return () => {
        cancelled = true;
      };
    }

    const hasNotif = "Notification" in window;
    setSupported(hasNotif);
    if (!hasNotif) return undefined;

    const currentPerm = Notification.permission;
    setPermission(currentPerm);

    const saved = readSavedPushEnabled();
    setEnabled(saved && currentPerm === "granted");

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker
        .register("/sw.js")
        .then((reg) => {
          swRegRef.current = reg;
        })
        .catch(() => {
          /* Không chặn nếu SW không hỗ trợ trên môi trường hiện tại */
        });

      const handleSwMessage = (event) => {
        if (event.data?.type === "CHAT_PUSH_CLICK") {
          clickHandlerRef.current?.(event.data.payload || {});
        }
      };
      navigator.serviceWorker.addEventListener("message", handleSwMessage);
      return () => navigator.serviceWorker.removeEventListener("message", handleSwMessage);
    }
    return undefined;
  }, []);

  // Đăng ký Web Push Subscription với backend (chạy nền trên Web Browser hỗ trợ PushManager)
  const registerWebPushSubscription = useCallback(async (fbUid) => {
    if (isTauriShell()) return;
    try {
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
      const reg = swRegRef.current || (await navigator.serviceWorker.ready);
      swRegRef.current = reg;
      if (!reg?.pushManager) return;

      const vapidRes = await getPushVapidKey().catch(() => null);
      const publicKey = vapidRes?.public_key;
      if (!publicKey) return;

      let sub = await reg.pushManager.getSubscription();
      if (!sub) {
        sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(publicKey),
        });
      }
      const subJson = sub.toJSON();
      if (subJson?.endpoint) {
        await subscribePush({
          endpoint: subJson.endpoint,
          p256dh: subJson.keys?.p256dh || "",
          auth: subJson.keys?.auth || "",
          facebook_user_id: fbUid || null,
        });
      }
    } catch (err) {
      console.warn("[WebPush Subscribe Note]", err?.message || err);
    }
  }, []);

  useEffect(() => {
    if (enabled && permission === "granted") {
      registerWebPushSubscription(facebookUserId);
    }
  }, [enabled, permission, facebookUserId, registerWebPushSubscription]);

  const showDesktopNotification = useCallback(({ title, body, tag, icon, data, playSound = true }) => {
    if (!enabledRef.current) return;
    if (!isTauriShell() && permissionRef.current !== "granted") return;

    deliverDesktopNotification({
      title,
      body,
      tag,
      icon,
      data,
      playSound,
      swRegistration: swRegRef.current,
      onClick: (payload) => clickHandlerRef.current?.(payload),
    });
  }, []);

  const togglePush = useCallback(async () => {
    if (typeof window === "undefined") return;
    if (!isTauriShell() && !("Notification" in window)) {
      toast.error("Trình duyệt này không hỗ trợ thông báo đẩy.");
      return;
    }
    if (busy) return;
    setBusy(true);
    try {
      if (enabled) {
        setEnabled(false);
        enabledRef.current = false;
        try {
          localStorage.setItem(PUSH_STORAGE_KEY, "0");
          window.dispatchEvent(new CustomEvent(PUSH_TOGGLE_EVENT, { detail: { enabled: false } }));
        } catch {
          /* ignore */
        }
        if (!isTauriShell()) {
          try {
            if (swRegRef.current?.pushManager) {
              const sub = await swRegRef.current.pushManager.getSubscription();
              if (sub) {
                await unsubscribePush(sub.endpoint).catch(() => {});
                await sub.unsubscribe().catch(() => {});
              }
            }
          } catch {
            /* ignore */
          }
        }
        toast.info("Đã tắt thông báo đẩy cho Quản lý Chat Page.");
        return;
      }

      let perm = "granted";
      if (isTauriShell()) {
        try {
          const { isPermissionGranted, requestPermission } = await import("@tauri-apps/plugin-notification");
          const already = await isPermissionGranted();
          perm = already ? "granted" : await requestPermission();
        } catch {
          perm = "granted";
        }
      } else {
        perm = Notification.permission;
        if (perm === "default") {
          perm = await Notification.requestPermission();
        }
      }
      setPermission(perm);

      if (perm !== "granted") {
        toast.error(
          isTauriShell()
            ? "Windows đang chặn thông báo từ ứng dụng này. Hãy bật lại trong Windows Settings → Notifications."
            : "Bạn đã chặn quyền thông báo trên trình duyệt. Hãy bật lại trong biểu tượng ổ khóa trên thanh địa chỉ."
        );
        return;
      }

      setEnabled(true);
      enabledRef.current = true;
      permissionRef.current = "granted";
      try {
        localStorage.setItem(PUSH_STORAGE_KEY, "1");
        window.dispatchEvent(new CustomEvent(PUSH_TOGGLE_EVENT, { detail: { enabled: true } }));
      } catch {
        /* ignore */
      }

      await registerWebPushSubscription(facebookUserId);

      toast.success("Đã bật thông báo đẩy! Bạn sẽ nhận được thông báo ngay khi có tin nhắn hoặc bình luận mới.");
      showDesktopNotification({
        title: "Quản lý Chat Page",
        body: isTauriShell()
          ? "Thông báo đẩy Windows đã kích hoạt! Khi đóng cửa sổ, app sẽ chạy ngầm ở khay hệ thống để báo tin nhắn mới."
          : "Thông báo đẩy đã được kích hoạt thành công!",
        tag: "fb-chat-push-test",
        playSound: true,
      });
    } finally {
      setBusy(false);
    }
  }, [busy, enabled, facebookUserId, registerWebPushSubscription, showDesktopNotification]);

  return {
    supported,
    permission,
    enabled,
    busy,
    togglePush,
    notifyIncoming: showDesktopNotification,
  };
}
