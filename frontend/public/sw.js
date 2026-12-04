/* Service Worker cho Thông báo đẩy (Web Push) của Quản lý Chat Page */

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "Quản lý Chat Page", body: event.data ? event.data.text() : "Bạn có thông báo mới" };
  }

  const title = data.title || "Quản lý Chat Page";
  const options = {
    body: data.body || "Bạn có tin nhắn hoặc thông báo mới",
    icon: data.icon || "/icon.svg",
    badge: "/icon.svg",
    tag: data.tag || "fb-chat-push",
    renotify: true,
    data: {
      url: data.target_url || "/chat/",
      conversationId: data.conversationId || null,
      notificationId: data.notificationId || null,
    },
  };

  event.waitUntil(
    Promise.all([
      self.registration.showNotification(title, options),
      typeof self.navigator?.setAppBadge === "function" && data.unread_count
        ? self.navigator.setAppBadge(Number(data.unread_count) || 1).catch(() => {})
        : Promise.resolve(),
    ]),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const payload = event.notification.data || {};
  const targetUrl = payload.url || "/chat/";

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if (client.url.includes("/chat") && "focus" in client) {
          client.postMessage({ type: "CHAT_PUSH_CLICK", payload });
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    }),
  );
});
