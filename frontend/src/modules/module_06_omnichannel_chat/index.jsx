"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  getChatPages,
  getChatStatus,
  getConversations,
  getMessages,
  getNotifications,
  mapNotification,
  resyncChatData,
  getSyncStatus,
  friendlyFbError,
  toUtcIso,
  parseAttachmentText,
  messagePreview,
  attachmentLabel,
  formatConversationSnippet,
  sendMessage,
  setConversationStarred,
  setConversationTags,
  markConversationRead,
  markConversationUnread,
  markNotificationRead,
  reactToMessage,
} from "./service";
import { invalidate } from "@/services/api-cache.mjs";
import PageList from "./components/PageList";
import PageSwitcher from "./components/PageSwitcher";
import AccountTokenModal from "./components/AccountTokenModal";
import useChatPushNotifications from "./hooks/useChatPushNotifications";
import ConversationList from "./components/ConversationList";
import ChatWindow from "./components/ChatWindow";
import NotificationDetail from "./components/NotificationDetail";
import { useResizableWidth, ResizeHandle } from "@/lib/use-resizable-width";

// Figma: "Quản lý chat Page" (1072:11951) — OmnichannelPanels (1072:12081)
// 3 cột: (1) Danh sách Page · (2) Khung chat (1072:12415) · (3) Hội thoại / Thông báo

async function fetchAll(notifQuery) {
  const [p, c, n, status] = await Promise.all([
    getChatPages(),
    getConversations(),
    getNotifications(notifQuery),
    getChatStatus(),
  ]);
  return { p, c, n, status };
}

/**
 * Dưới ngưỡng này (độ rộng vùng 3 cột) thì chuyển sang bố cục 2 cột:
 * cột Page + cột thứ hai đổi qua lại giữa Danh sách hội thoại/thông báo và Chi tiết.
 */
/**
 * Hẹp hơn mức này thì không đủ cho 2 cột (chi tiết 360 + hội thoại 320 + nút Page)
 * -> chuyển bố cục 1 cột, đi lần lượt:
 * Danh sách Page -> Hội thoại/Thông báo -> Chi tiết (mỗi cấp có nút quay lại).
 */
const COMPACT_LAYOUT_WIDTH = 760;

/** Đo độ rộng thật của hàng cột để quyết định bố cục (chính xác hơn dựa theo viewport) */
function useRowWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect?.width ?? 0;
      if (w > 0) setWidth(w);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, width };
}

const normalize = (s) =>
  String(s || "")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase();

export default function OmnichannelChatModule() {
  const [pages, setPages] = useState([]);
  const [totalPages, setTotalPages] = useState(0);
  const [conversations, setConversations] = useState([]);
  const [notifications, setNotifications] = useState([]);
  // Backend lo loc + phan trang, nen phai giu ca so trang va badge no tra ve
  const [notifMeta, setNotifMeta] = useState({
    unreadCounts: {}, pageUnread: {}, page: 1, totalPages: 1, forKey: null,
  });
  const [loadingMoreNotif, setLoadingMoreNotif] = useState(false);
  const [isMock, setIsMock] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [chatStatus, setChatStatus] = useState(null); // { has_accounts, accounts_count, has_pages, pages_count }
  const [resetting, setResetting] = useState(false);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const [selectedAccount, setSelectedAccount] = useState("ALL");
  const [compactShowList, setCompactShowList] = useState(false); // bố cục 1 cột: đã vào Hội thoại chưa

  const [activePageId, setActivePageId] = useState(null); // null = tất cả các trang
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState("conversations");
  const [filter, setFilter] = useState("all");
  const [starOnly, setStarOnly] = useState(false);
  const [selectedTag, setSelectedTag] = useState(null);
  const [sort, setSort] = useState("newest");
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [openedNotificationId, setOpenedNotificationId] = useState(null); // thông báo đang mở chi tiết
  const [notificationType, setNotificationType] = useState("interaction");
  const [notificationFilter, setNotificationFilter] = useState("all");
  // Tin nhắn đã tải, theo id hội thoại (chưa có key = chưa tải)
  const [messagesByConversation, setMessagesByConversation] = useState({});
  const loadingMessages = useRef(new Set());
  const activeConvRef = useRef(null); // hội thoại đang mở, cho WS đọc mà không phải reconnect
  const tabRef = useRef("conversations"); // tab hiện hành (conversations / notifications)
  const seenPushKeysRef = useRef(new Set()); // chống bắn trùng thông báo đẩy giữa Local WS & VPS WS
  const wsOpenRef = useRef(false); // WS đang mở hay không, để tắt polling khi realtime khoẻ
  const notifQueryRef = useRef(null); // bộ lọc thông báo hiện hành, cho WS đọc
  const pagesRef = useRef([]); // danh sách Page mới nhất cho WS đọc tên Page khi bắn push notification
  const notifyIncomingRef = useRef(null);

  useEffect(() => {
    pagesRef.current = pages;
  }, [pages]);

  const primaryFbUid = selectedAccount !== "ALL"
    ? selectedAccount
    : (pages[0]?.facebookUserId || null);

  const chatPush = useChatPushNotifications({
    facebookUserId: primaryFbUid,
    onNotificationClick: (payload = {}) => {
      if (payload.pageId) {
        setSelectedPageId((cur) => (cur && cur !== String(payload.pageId) ? null : cur));
      }
      if (payload.conversationId) {
        setTab("conversations");
        setOpenedNotificationId(null);
        setActiveConversationId(payload.conversationId);
        setCompactShowList(true);
      } else if (payload.notificationId) {
        setTab("notifications");
        if (payload.notificationType) setNotificationType(payload.notificationType);
        setOpenedNotificationId(payload.notificationId);
        setCompactShowList(true);
      }
    },
  });

  useEffect(() => {
    notifyIncomingRef.current = chatPush.notifyIncoming;
  }, [chatPush.notifyIncoming]);

  useEffect(() => {
    activeConvRef.current = activeConversationId;
  }, [activeConversationId]);

  useEffect(() => {
    tabRef.current = tab;
  }, [tab]);

  const applyData = ({ p, c, n, status }) => {
    setPages(p.pages || []);
    setTotalPages(p.total ?? (p.pages || []).length);
    setConversations(c.conversations || []);
    setNotifications(n.notifications || []);
    setNotifMeta({
      total: n.total ?? 0,
      unreadCounts: n.unreadCounts || {},
      typeCounts: n.typeCounts || {},
      pageUnread: n.pageUnread || {},
      page: n.page || 1,
      totalPages: n.totalPages || 1,
      forKey: n.forKey ?? null,
    });
    setIsMock(Boolean(p.isMock || c.isMock));
    // Chỉ coi là lỗi khi tải Page/Hội thoại hỏng (thông báo lỗi nhẹ hơn, không chặn)
    setLoadError(p.error || c.error || "");
    if (status) setChatStatus(status);
    setLoading(false);
  };

  // Lưới an toàn: 3 hàm tải đều tự bắt lỗi, nhưng nếu có gì lọt ra thì vẫn phải
  // tắt skeleton — để treo mãi còn khó hiểu hơn là danh sách rỗng kèm báo lỗi.
  const failData = (err) => {
    setLoadError(err?.message || "Không tải được dữ liệu");
    setLoading(false);
  };

  // Bộ lọc thông báo hiện hành — Backend lọc chứ không phải FE nữa
  const selectedFbUid = selectedAccount !== "ALL" ? selectedAccount : null;
  const notifQuery = useMemo(
    () => ({
      pageId: activePageId,
      type: notificationType,
      filter: notificationFilter,
      facebookUserId: selectedFbUid,
    }),
    [activePageId, notificationType, notificationFilter, selectedFbUid],
  );
  const notifQueryKey = `${selectedFbUid || ""}|${activePageId || ""}|${notificationType}|${notificationFilter}`;

  const reload = () => {
    setLoading(true);
    setLoadError("");
    fetchAll(notifQuery)
      .then((data) => applyData({ ...data, n: { ...data.n, forKey: notifQueryKey } }))
      .catch(failData);
  };

  useEffect(() => {
    let cancelled = false;
    fetchAll(notifQuery)
      .then((data) => !cancelled && applyData({ ...data, n: { ...data.n, forKey: notifQueryKey } }))
      .catch((err) => !cancelled && failData(err));
    return () => {
      cancelled = true;
    };
    // Chỉ chạy một lần lúc dựng; đổi bộ lọc đã có effect riêng bên dưới lo
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /**
   * Đổi Page / tab / bộ lọc -> hỏi lại Backend từ trang 1.
   *
   * Bỏ qua lần đầu vì `fetchAll` ở trên đã tải đúng bộ lọc mặc định rồi, không
   * thì một lần mở Chat lại gọi thông báo hai lượt.
   */
  useEffect(() => {
    notifQueryRef.current = notifQuery;
  }, [notifQuery]);

  const firstNotifLoad = useRef(true);
  useEffect(() => {
    if (firstNotifLoad.current) {
      firstNotifLoad.current = false;
      return undefined;
    }
    let cancelled = false;
    getNotifications({ ...notifQuery, page: 1 }).then((res) => {
      if (cancelled) return;
      setNotifications(res.notifications || []);
      setNotifMeta({
        total: res.total ?? 0,
        unreadCounts: res.unreadCounts || {},
        typeCounts: res.typeCounts || {},
        pageUnread: res.pageUnread || {},
        page: res.page || 1,
        totalPages: res.totalPages || 1,
        forKey: notifQueryKey,
      });
    });
    return () => {
      cancelled = true;
    };
  }, [notifQuery, notifQueryKey]);

  // Đổi Page/tab/bộ lọc là phải hỏi lại Backend, có độ trễ thật -> hiện khung
  // xương. So khoá đã tải với khoá đang chọn thay vì giữ thêm một cờ loading.
  const notificationsLoading = loading || notifMeta.forKey !== notifQueryKey;

  /** Cuộn tới đáy danh sách thông báo -> xin trang kế tiếp, nối vào cuối */
  const loadMoreNotifications = () => {
    if (loadingMoreNotif || notifMeta.page >= notifMeta.totalPages) return;
    setLoadingMoreNotif(true);
    getNotifications({ ...notifQuery, page: notifMeta.page + 1 })
      .then((res) => {
        const fresh = res.notifications || [];
        setNotifications((prev) => {
          const seen = new Set(prev.map((x) => x.id));
          return [...prev, ...fresh.filter((x) => !seen.has(x.id))];
        });
        setNotifMeta((m) => ({
          ...m,
          total: res.total ?? m.total,
          unreadCounts: res.unreadCounts || m.unreadCounts,
          typeCounts: res.typeCounts || m.typeCounts,
          pageUnread: res.pageUnread || m.pageUnread,
          page: res.page || m.page + 1,
          totalPages: res.totalPages || m.totalPages,
        }));
      })
      .finally(() => setLoadingMoreNotif(false));
  };

  // Lắng nghe sự kiện Realtime (Tin nhắn & Thông báo mới) từ WebSocket Backend (Local + VPS Webhook)
  useEffect(() => {
    let destroyed = false;

    const handleWsMessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === "message" && payload.data) {
          const msgData = payload.data;
          const convId = `${msgData.page_id}_${msgData.sender_id}`;
          // Bóc tiền tố "[image] ..." thành đính kèm, tránh hiện nguyên link dưới dạng text
          const parsed = parseAttachmentText(msgData.text);
          const incomingMsg = {
            id: String(msgData.id || msgData.facebook_message_id),
            facebookMessageId: msgData.facebook_message_id || undefined,
            direction: msgData.direction === "outbound" ? "out" : "in",
            text: parsed.text,
            attachment: parsed.attachment,
            attachments: parsed.attachments,
            createdAt: toUtcIso(msgData.created_at) || new Date().toISOString(),
          };

          // Thêm tin nhắn mới vào cuộc hội thoại (chống trùng với tin optimistic mình vừa gửi)
          setMessagesByConversation((all) => {
            const currentList = all[convId] || [];
            // Đã có đúng tin này theo id thật -> bỏ qua
            if (currentList.some((m) => m.id === incomingMsg.id)) return all;
            // Tin do mình vừa gửi (id local-..., cùng chiều & nội dung) -> gắn id thật thay vì thêm bản mới
            if (incomingMsg.direction === "out") {
              const idx = currentList.findIndex(
                (m) =>
                  String(m.id).startsWith("local-") &&
                  m.direction === "out" &&
                  (
                    (m.text || "") === (incomingMsg.text || "") ||
                    (m.attachment && incomingMsg.attachment)
                  ),
              );
              if (idx !== -1) {
                const next = currentList.slice();
                const existingAtt = next[idx].attachment;
                next[idx] = {
                  ...next[idx],
                  id: incomingMsg.id,
                  facebookMessageId: incomingMsg.facebookMessageId || next[idx].facebookMessageId,
                  status: undefined,
                  attachment: existingAtt?.url
                    ? {
                        ...incomingMsg.attachment,
                        url: existingAtt.url,
                        name: existingAtt.name || incomingMsg.attachment?.name,
                      }
                    : incomingMsg.attachment,
                };
                return { ...all, [convId]: next };
              }
            }
            if (incomingMsg.direction === "in") {
              const updatedList = currentList.map((m) =>
                m.direction === "out" ? { ...m, status: "seen", isRead: true } : m
              );
              return { ...all, [convId]: [...updatedList, incomingMsg] };
            }
            return { ...all, [convId]: [...currentList, incomingMsg] };
          });

          if (activeConvRef.current === convId && msgData.direction === "inbound") {
            if (!isMock) markConversationRead(convId).catch(() => {});
          }

          // Bắn thông báo đẩy desktop khi có tin nhắn đến mới (khi đang ẩn tab, đang ở tab Thông báo, hoặc mở hội thoại khác)
          if (
            msgData.direction === "inbound" &&
            (document.hidden || tabRef.current !== "conversations" || activeConvRef.current !== convId)
          ) {
            const pushKey = `msg_${msgData.facebook_message_id || msgData.id || `${convId}_${msgData.created_at}`}`;
            if (!seenPushKeysRef.current.has(pushKey)) {
              seenPushKeysRef.current.add(pushKey);
              if (seenPushKeysRef.current.size > 150) {
                seenPushKeysRef.current.delete(seenPushKeysRef.current.values().next().value);
              }
              const matchedPage = pagesRef.current.find((p) => p.id === String(msgData.page_id));
              const pageTitle = payload.page_name || matchedPage?.name || "Fanpage";
              const senderLabel = msgData.sender_name || "Khách hàng";
              const previewText = messagePreview(msgData.text) || attachmentLabel() || "Tin nhắn mới";
              notifyIncomingRef.current?.({
                title: `${senderLabel} · ${pageTitle}`,
                body: previewText,
                tag: pushKey,
                icon: matchedPage?.avatar || "/icon.svg",
                data: { conversationId: convId, pageId: String(msgData.page_id) },
              });
            }
          }

          // Cập nhật thẻ hội thoại ở sidebar
          setConversations((list) => {
            const target = list.find((c) => c.id === convId);
            const isCurrentActive = activeConvRef.current === convId;
            const isOut = msgData.direction === "outbound";
            const custName = msgData.sender_name || target?.customerName || `KH: ${String(msgData.sender_id).slice(0, 8)}`;
            const rawSnippet = messagePreview(msgData.text) || attachmentLabel();
            const lastMsgText = formatConversationSnippet(rawSnippet, isOut, custName);

            if (target) {
              const rest = list.filter((c) => c.id !== convId);
              const updated = {
                ...target,
                lastMessage: lastMsgText,
                updatedAt: incomingMsg.createdAt,
                unread: isCurrentActive ? false : msgData.direction === "inbound",
                replied: msgData.direction === "outbound",
              };
              return [updated, ...rest];
            } else {
              const newConv = {
                id: convId,
                pageId: String(msgData.page_id),
                senderId: String(msgData.sender_id),
                customer: String(msgData.sender_id),
                customerName: msgData.sender_name || `KH: ${String(msgData.sender_id).slice(0, 8)}`,
                avatar: msgData.avatar_url || null,
                lastMessage: lastMsgText,
                updatedAt: incomingMsg.createdAt,
                unread: !isCurrentActive && msgData.direction === "inbound",
                replied: msgData.direction === "outbound",
                tags: [],
                starred: false,
              };
              return [newConv, ...list];
            }
          });
        } else if (payload.type === "read" && payload.data) {
          const { page_id, sender_id, watermark, mid } = payload.data;
          const targetPageId = String(page_id || "");
          const targetSenderId = String(sender_id || "");
          const convId = `${targetPageId}_${targetSenderId}`;

          setMessagesByConversation((all) => {
            const matchedKey = Object.keys(all).find(
              (k) => k === convId || (k.includes(targetPageId) && k.includes(targetSenderId))
            ) || convId;

            const list = all[matchedKey];
            if (!list || list.length === 0) return all;

            const next = list.map((m) => {
              if (m.direction === "out") {
                const isTarget = mid ? String(m.id) === String(mid) : true;
                if (isTarget) {
                  return { ...m, status: "seen", isRead: true };
                }
              }
              return m;
            });
            return { ...all, [matchedKey]: next };
          });
        } else if (payload.type === "reaction" && payload.data) {
          const { facebook_message_id, reactions, reaction, id } = payload.data;
          const emojiVal = reaction || reactions || null;
          setMessagesByConversation((all) => {
            let updated = false;
            const nextAll = { ...all };
            for (const [convId, list] of Object.entries(all)) {
              if (!Array.isArray(list)) continue;
              const idx = list.findIndex(
                (m) =>
                  (facebook_message_id && (m.facebookMessageId === facebook_message_id || String(m.id) === String(facebook_message_id))) ||
                  (id && String(m.id) === String(id))
              );
              if (idx !== -1) {
                const nextList = [...list];
                nextList[idx] = { ...nextList[idx], reaction: emojiVal };
                nextAll[convId] = nextList;
                updated = true;
                break;
              }
            }
            return updated ? nextAll : all;
          });
        } else if (payload.type === "comment_reaction" && payload.data) {
          // Bắn CustomEvent lên window để NotificationDetail / CommentThread bắt được realtime
          window.dispatchEvent(new CustomEvent("fb_comment_reaction", { detail: payload.data }));
        } else if (payload.type === "notification_remove" && payload.data) {
          invalidate("/api/facebook/notifications");
          const { id, page_id: pid, was_unread, notification_type } = payload.data;
          setNotifications((prev) => prev.filter((n) => String(n.id) !== String(id) && String(n.rawId) !== String(id)));
          if (was_unread) {
            const typeKey = notification_type || "reaction";
            setNotifMeta((m) => {
              const currentTotal = typeof m.total === "number" ? m.total : 0;
              const currentUnread = (m.unreadCounts && m.unreadCounts[typeKey]) || 0;
              const currentPageUnread = (m.pageUnread && m.pageUnread[String(pid)]) || 0;
              return {
                ...m,
                total: Math.max(0, currentTotal - 1),
                unreadCounts: {
                  ...m.unreadCounts,
                  [typeKey]: Math.max(0, currentUnread - 1),
                },
                pageUnread: pid
                  ? {
                      ...m.pageUnread,
                      [String(pid)]: Math.max(0, currentPageUnread - 1),
                    }
                  : m.pageUnread,
              };
            });
          }
        } else if (payload.type === "notification" && payload.data) {
          invalidate("/api/facebook/notifications");
          const incomingNotif = mapNotification(payload.data);

          // Phát CustomEvent fb_new_notification để NotificationDetail tự động tải lại nếu đang mở bài viết này
          window.dispatchEvent(new CustomEvent("fb_new_notification", { detail: payload.data }));

          // Bắn thông báo đẩy desktop khi có bình luận / tương tác bài viết mới từ khách (bỏ qua cập nhật tự trả lời / tự thả cảm xúc)
          if (incomingNotif.unread && !payload.data.is_replied && !payload.data.my_reaction) {
            const pushKey = `notif_${payload.data.facebook_notification_id || incomingNotif.id}`;
            if (!seenPushKeysRef.current.has(pushKey)) {
              seenPushKeysRef.current.add(pushKey);
              if (seenPushKeysRef.current.size > 150) {
                seenPushKeysRef.current.delete(seenPushKeysRef.current.values().next().value);
              }
              const matchedPage = pagesRef.current.find((p) => p.id === String(incomingNotif.pageId));
              const pageTitle = payload.data.page_name || payload.page_name || matchedPage?.name || "Fanpage";
              const bodyText =
                (incomingNotif.text || payload.data.title || "").trim() || "Có tương tác mới trên bài viết";
              notifyIncomingRef.current?.({
                title: pageTitle,
                body: bodyText,
                tag: `fb-notif-${incomingNotif.id}`,
                icon: matchedPage?.avatar || "/icon.svg",
                data: {
                  notificationId: incomingNotif.id,
                  notificationType: incomingNotif.type,
                  pageId: incomingNotif.pageId,
                },
              });
            }
          }

          const q = notifQueryRef.current || {};
          const matchPage = !q.pageId || incomingNotif.pageId === q.pageId;
          const matchType = !q.type || incomingNotif.type === q.type;
          const matchFilter =
            !q.filter || q.filter === "all"
              ? true
              : q.filter === "unread"
                ? incomingNotif.unread
                : !incomingNotif.replied;

          if (matchPage && matchType && matchFilter) {
            setNotifications((prev) => [incomingNotif, ...prev.filter((n) => n.id !== incomingNotif.id)]);
          }

          if (incomingNotif.unread) {
            const pid = String(incomingNotif.pageId || "");
            setNotifMeta((m) => ({
              ...m,
              total: (m.total || 0) + 1,
              typeCounts: {
                ...m.typeCounts,
                [incomingNotif.type]: (m.typeCounts?.[incomingNotif.type] || 0) + 1,
              },
              unreadCounts: matchPage
                ? {
                    ...m.unreadCounts,
                    [incomingNotif.type]: (m.unreadCounts[incomingNotif.type] || 0) + 1,
                  }
                : m.unreadCounts,
              pageUnread: pid
                ? {
                    ...m.pageUnread,
                    [pid]: (m.pageUnread[pid] || 0) + 1,
                  }
                : m.pageUnread,
            }));
          }
        }
      } catch (err) {
        console.error("[WS Message Error]", err);
      }
    };

    const createManagedSocket = (url, trackWebhookOpen = false) => {
      let ws = null;
      let timer = null;
      let retryTimeout = null;

      const connect = () => {
        if (destroyed) return;
        try {
          ws = new WebSocket(url);
          ws.onopen = () => {
            if (trackWebhookOpen) wsOpenRef.current = true;
            timer = setInterval(() => {
              if (ws && ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: "ping" }));
              }
            }, 25000);
          };
          ws.onmessage = handleWsMessage;
          ws.onclose = () => {
            if (trackWebhookOpen) wsOpenRef.current = false;
            clearInterval(timer);
            if (!destroyed) {
              retryTimeout = setTimeout(connect, 3000);
            }
          };
          ws.onerror = () => {
            if (ws) ws.close();
          };
        } catch (e) {
          console.warn("[WS Connect Error]", url, e);
        }
      };

      connect();

      return () => {
        clearInterval(timer);
        clearTimeout(retryTimeout);
        if (ws) ws.close();
      };
    };

    // 1. Kết nối tới Local Engine (127.0.0.1:28129) để nhận phản hồi tức thì từ thao tác local
    const isTauri =
      typeof window !== "undefined" &&
      Boolean(window.__TAURI_INTERNALS__ || window.__TAURI__ || window.location?.hostname === "tauri.localhost");
    const host = isTauri ? "127.0.0.1" : (typeof window !== "undefined" ? window.location.hostname : "127.0.0.1");
    const proto = isTauri
      ? "ws:"
      : (typeof window !== "undefined" && window.location.protocol === "https:" ? "wss:" : "ws:");
    const localWsUrl = `${proto}//${host}:28129/api/facebook/ws/all`;

    // 2. Kết nối tới VPS Webhook Server (adagroupservice.com) để Desktop App nhận webhook Meta realtime không cần ngrok
    const publicBase = (process.env.NEXT_PUBLIC_MEDIA_BASE_URL || "https://adagroupservice.com")
      .trim()
      .replace(/\/+$/, "");
    const remoteWsUrl = publicBase
      ? `${publicBase.replace(/^http/i, "ws")}/api/facebook/ws/all`
      : "";

    const hasDistinctRemote = Boolean(remoteWsUrl && remoteWsUrl !== localWsUrl);
    const closeLocal = createManagedSocket(localWsUrl, !hasDistinctRemote);
    const closeRemote = hasDistinctRemote ? createManagedSocket(remoteWsUrl, true) : () => {};

    return () => {
      destroyed = true;
      wsOpenRef.current = false;
      closeLocal();
      closeRemote();
    };
  }, []);

  const confirmReset = async () => {
    setResetConfirmOpen(false);
    setResetting(true);
    setLoading(true);

    const resetRes = await resyncChatData();
    if (resetRes?.success === false) {
      setLoadError(resetRes.error || "Xóa dữ liệu thất bại.");
      setResetting(false);
      setLoading(false);
      return;
    }

    // Dọn dẹp trắng toàn bộ state & cache GET hiện tại (không tự động kéo lại)
    setSelectedAccount("ALL");
    setActivePageId(null);
    setActiveConversationId(null);
    setOpenedNotificationId(null);
    setMessagesByConversation({});
    loadingMessages.current.clear();
    setPages([]);
    setTotalPages(0);
    setConversations([]);
    setNotifications([]);
    setNotifMeta({
      total: 0,
      unreadCounts: {},
      typeCounts: {},
      pageUnread: {},
      page: 1,
      totalPages: 1,
      forKey: notifQueryKey,
    });
    invalidate("/api/facebook/pages");
    invalidate("/api/facebook/conversations");
    invalidate("/api/facebook/notifications");
    invalidate("/api/facebook/status");

    try {
      const status = await getChatStatus();
      setChatStatus(status || null);
    } catch {
      /* ignore */
    } finally {
      setResetting(false);
      setLoading(false);
    }
  };

  /**
   * Số thông báo chưa đọc theo từng Page — lấy từ Backend.
   *
   * Trước đây đếm trên mảng `notifications`, đúng khi FE còn tải toàn bộ. Sau
   * khi phân trang thì mảng đó chỉ còn 25 bản ghi của một trang, đã lọc sẵn theo
   * Page đang chọn — nên chọn một Page là 97 Page còn lại tụt về 0.
   */
  const unreadNotifsByPage = useMemo(() => notifMeta.pageUnread || {}, [notifMeta.pageUnread]);

  const unreadConvsByPage = useMemo(() => {
    const map = {};
    for (const c of conversations) {
      if (c.unread) {
        const pid = String(c.pageId);
        map[pid] = (map[pid] || 0) + 1;
      }
    }
    return map;
  }, [conversations]);

  const sortedPages = useMemo(() => {
    return [...pages]
      .map((p) => {
        const pid = String(p.id);
        const unread = (unreadNotifsByPage[pid] || 0) + (unreadConvsByPage[pid] || 0);
        return { ...p, unread };
      })
      .sort((a, b) => {
        if (b.unread !== a.unread) return b.unread - a.unread;
        return 0;
      });
  }, [pages, unreadNotifsByPage, unreadConvsByPage]);

  const pagesById = useMemo(() => Object.fromEntries(sortedPages.map((p) => [p.id, p])), [sortedPages]);

  const accountOptions = useMemo(() => {
    const map = new Map();
    for (const p of sortedPages) {
      const key = p.facebookUserId || p.accountUid || "";
      if (!key) continue;
      const existing = map.get(key);
      if (existing) {
        existing.count += 1;
        if (!existing.hasNamed && p.accountName) {
          existing.label = p.accountName;
          existing.hasNamed = true;
        }
      } else {
        map.set(key, {
          value: key,
          label: p.accountName || `Tài khoản ${p.accountUid || key}`,
          hasNamed: Boolean(p.accountName),
          count: 1,
        });
      }
    }
    return [...map.values()].sort((a, b) => b.count - a.count);
  }, [sortedPages]);

  const visiblePages = useMemo(() => {
    let list = sortedPages;
    if (selectedAccount !== "ALL") {
      list = list.filter((p) => (p.facebookUserId || p.accountUid || "") === selectedAccount);
    }
    const q = normalize(search.trim());
    return q ? list.filter((p) => normalize(p.name).includes(q)) : list;
  }, [sortedPages, selectedAccount, search]);

  const accountPageIds = useMemo(() => {
    if (selectedAccount === "ALL") return null;
    return new Set(
      sortedPages
        .filter((p) => (p.facebookUserId || p.accountUid || "") === selectedAccount)
        .map((p) => p.id),
    );
  }, [sortedPages, selectedAccount]);

  const visibleConversations = useMemo(() => {
    let list = conversations;
    if (activePageId) list = list.filter((c) => c.pageId === activePageId);
    else if (accountPageIds) list = list.filter((c) => accountPageIds.has(c.pageId));
    if (filter === "unread") list = list.filter((c) => c.unread);
    if (filter === "unreplied") list = list.filter((c) => !c.replied);
    if (filter === "starred" || starOnly) list = list.filter((c) => c.starred);
    if (selectedTag) list = list.filter((c) => Array.isArray(c.tags) && c.tags.includes(selectedTag));
    const dir = sort === "newest" ? -1 : 1;
    return [...list].sort((a, b) => dir * (new Date(a.updatedAt) - new Date(b.updatedAt)));
  }, [conversations, activePageId, accountPageIds, filter, starOnly, selectedTag, sort]);

  const activeConversation = conversations.find((c) => c.id === activeConversationId) || null;

  const updateConversation = (id, patch) =>
    setConversations((list) => list.map((c) => (c.id === id ? { ...c, ...(typeof patch === "function" ? patch(c) : patch) } : c)));

  const setThread = (conversationId, update) =>
    setMessagesByConversation((all) => ({ ...all, [conversationId]: update(all[conversationId] || []) }));

  const patchMessage = (conversationId, messageId, patch) =>
    setThread(conversationId, (list) => list.map((m) => (m.id === messageId ? { ...m, ...patch } : m)));

  const loadMessages = (id) => {
    if (loadingMessages.current.has(id)) return;
    loadingMessages.current.add(id);
    getMessages(id)
      .then((res) => {
        if (res?.messages) {
          setMessagesByConversation((all) => ({ ...all, [id]: res.messages }));
          if (res.messages.length > 0) {
            const lastM = res.messages[res.messages.length - 1];
            const rawSnippet = messagePreview(lastM.text) || (lastM.attachment ? attachmentLabel(lastM.attachment.type) : "");
            const isOut = lastM.direction === "out" || lastM.direction === "outbound";
            setConversations((list) =>
              list.map((c) => {
                if (c.id !== id) return c;
                return {
                  ...c,
                  lastMessage: formatConversationSnippet(rawSnippet, isOut, c.customerName),
                  updatedAt: lastM.createdAt || new Date().toISOString(),
                  replied: isOut,
                };
              })
            );
          }
        }
      })
      .finally(() => loadingMessages.current.delete(id));
  };

  // Fallback: chỉ hỏi lại tin nhắn khi WS realtime KHÔNG hoạt động (tránh tải trùng)
  useEffect(() => {
    if (!activeConversationId) return;
    const interval = setInterval(() => {
      if (wsOpenRef.current) return; // WS đang khoẻ -> tin mới đã về qua realtime, bỏ qua
      // fresh: đây là đường duy nhất để tin về khi WS chết, không được ăn cache
      getMessages(activeConversationId, { fresh: true }).then((res) => {
        if (res?.messages && res.messages.length > 0) {
          setMessagesByConversation((all) => {
            const current = all[activeConversationId] || [];
            if (
              current.length !== res.messages.length ||
              current[current.length - 1]?.id !== res.messages[res.messages.length - 1]?.id
            ) {
              return { ...all, [activeConversationId]: res.messages };
            }
            return all;
          });
          const lastM = res.messages[res.messages.length - 1];
          const rawSnippet = messagePreview(lastM.text) || (lastM.attachment ? attachmentLabel(lastM.attachment.type) : "");
          const isOut = lastM.direction === "out" || lastM.direction === "outbound";
          setConversations((list) =>
            list.map((c) => {
              if (c.id !== activeConversationId) return c;
              return {
                ...c,
                lastMessage: formatConversationSnippet(rawSnippet, isOut, c.customerName),
                updatedAt: lastM.createdAt || new Date().toISOString(),
                replied: isOut,
              };
            })
          );
        }
      });
    }, 3000);
    return () => clearInterval(interval);
  }, [activeConversationId]);

  // Định kỳ đồng bộ danh sách hội thoại để luôn hiển thị tin nhắn mới nhất
  useEffect(() => {
    const refreshConversations = () => {
      // Khi WebSocket đang kết nối bình thường, tin nhắn đã về realtime -> bỏ qua polling định kỳ
      if (wsOpenRef.current) return;

      // fresh: cùng lý do như vòng hỏi lại tin nhắn ở trên
      getConversations({}, { fresh: true }).then((res) => {
        if (res?.conversations && res.conversations.length > 0) {
          setConversations((prev) => {
            const newMap = new Map(res.conversations.map((c) => [c.id, c]));
            return prev.map((c) => {
              const fresh = newMap.get(c.id);
              if (fresh) {
                newMap.delete(c.id);
                // Giữ nguyên trạng thái unread nếu người dùng chưa mở hội thoại đó
                const isCurrentActive = activeConvRef.current === c.id;
                const isUnread = isCurrentActive ? false : Boolean(c.unread || fresh.unread);
                return { ...c, ...fresh, unread: isUnread };
              }
              return c;
            }).concat(
              Array.from(newMap.values()).map((c) => ({
                ...c,
                unread: activeConvRef.current === c.id ? false : Boolean(c.unread),
              }))
            );
          });
        }
      }).catch(() => {});
    };

    const interval = setInterval(refreshConversations, 10000);
    return () => clearInterval(interval);
  }, []);

  const selectConversation = (id) => {
    setOpenedNotificationId(null); // mở hội thoại thì đóng chi tiết thông báo
    setActiveConversationId(id);
    // Mở hội thoại -> coi như đã xem
    updateConversation(id, { unread: false });
    if (!isMock) markConversationRead(id).catch(() => {});
    loadMessages(id);
  };

  /** Gửi lên Engine; đang xem dữ liệu mẫu thì chỉ thêm tin trên giao diện */
  const deliver = (conversationId, message) => {
    if (isMock) return;
    patchMessage(conversationId, message.id, { status: "sending" });
    sendMessage(conversationId, { text: message.text, attachment: message.attachment, replyToId: message.replyTo?.id })
      // Giữ nguyên id local-... (KHÔNG gắn message_id của HTTP = Facebook mid), chỉ bỏ cờ "sending" và lưu facebookMessageId.
      // WS echo dùng id DB (trùng với getMessages) sẽ tự reconcile tin local-... này -> tránh trùng.
      .then((res) =>
        patchMessage(conversationId, message.id, {
          status: undefined,
          ...(res?.message_id ? { facebookMessageId: res.message_id } : {}),
        }),
      )
      .catch(() => patchMessage(conversationId, message.id, { status: "failed" }));
  };

  const handleSend = (conversationId, { text, attachment, attachments, replyTo }) => {
    // Nếu có danh sách nhiều đính kèm
    const attList = attachments && attachments.length > 0 ? attachments : attachment ? [attachment] : [];

    if (attList.length > 0) {
      attList.forEach((att, index) => {
        // Chỉ đính kèm nội dung văn bản ở tin nhắn đầu tiên (nếu có nhập text)
        const msgText = index === 0 ? text || "" : "";
        const message = {
          id: `local-${Date.now()}-${index}`,
          direction: "out",
          text: msgText,
          attachment: att,
          replyTo: index === 0 ? replyTo : undefined,
          createdAt: new Date(Date.now() + index * 50).toISOString(),
          status: isMock ? undefined : "sending",
        };
        setThread(conversationId, (list) => [...list, message]);
        const preview = msgText || attachmentLabel(att?.type);
        updateConversation(conversationId, {
          replied: true,
          unread: false,
          lastMessage: `Bạn: ${preview}`,
          updatedAt: message.createdAt,
        });
        deliver(conversationId, message);
      });
      return;
    }

    // Trường hợp chỉ có văn bản (không đính kèm)
    const message = {
      id: `local-${Date.now()}`,
      direction: "out",
      text,
      attachment: undefined,
      replyTo,
      createdAt: new Date().toISOString(),
      status: isMock ? undefined : "sending",
    };
    setThread(conversationId, (list) => [...list, message]);
    const preview = text || "";
    updateConversation(conversationId, {
      replied: true,
      unread: false,
      lastMessage: `Bạn: ${preview}`,
      updatedAt: message.createdAt,
    });
    deliver(conversationId, message);
  };

  const handleToggleStar = (conversation) => {
    const starred = !conversation.starred;
    updateConversation(conversation.id, { starred });
    if (!isMock) setConversationStarred(conversation.id, starred).catch(() => updateConversation(conversation.id, { starred: !starred }));
  };

  const handleToggleTag = (conversation, tagId) => {
    const current = conversation.tags || [];
    const tags = current.includes(tagId) ? current.filter((t) => t !== tagId) : [...current, tagId];
    updateConversation(conversation.id, { tags });
    if (!isMock) setConversationTags(conversation.id, tags).catch(() => updateConversation(conversation.id, { tags: current }));
  };

  const openNotification = (id) => {
    const target = notifications.find((n) => n.id === id) || null;
    if (target && target.unread) {
      setNotifications((list) => list.map((n) => (n.id === id ? { ...n, unread: false } : n)));
      // Giảm ngay số đếm chưa đọc trên tab con và badge của Page tương ứng
      setNotifMeta((prev) => {
        const typeKey = target.type === "interaction" ? "interaction" : "comment";
        const oldTypeUnread = prev.unreadCounts?.[typeKey] || 0;
        const pageKey = String(target.pageId);
        const oldPageUnread = prev.pageUnread?.[pageKey] || 0;

        return {
          ...prev,
          total: Math.max(0, (prev.total || 0) - 1),
          typeCounts: {
            ...prev.typeCounts,
            [typeKey]: Math.max(0, (prev.typeCounts?.[typeKey] || 0) - 1),
          },
          unreadCounts: {
            ...prev.unreadCounts,
            [typeKey]: Math.max(0, oldTypeUnread - 1),
          },
          pageUnread: {
            ...prev.pageUnread,
            [pageKey]: Math.max(0, oldPageUnread - 1),
          },
        };
      });
    }
    if (!isMock) markNotificationRead(target?.rawId || id).catch(() => {});
    setActiveConversationId(null); // mở chi tiết thông báo thì đóng khung chat
    setOpenedNotificationId(id);
  };

  const openedNotification = notifications.find((n) => n.id === openedNotificationId) || null;

  // Bố cục theo độ rộng thật: đủ rộng -> 2 cột (chi tiết + hội thoại, Page thu thành nút);
  // hẹp (compact) -> 1 cột đi lần lượt
  const { ref: rowRef, width: rowWidth } = useRowWidth();
  const compact = rowWidth > 0 && rowWidth < COMPACT_LAYOUT_WIDTH;

  // Kéo dãn độ rộng 2 cột (giống thanh sidebar), nhớ lại bằng localStorage.
  // getAvailableMax chặn không cho kéo quá chỗ trống còn lại → không tràn ngang cả trang.
  const MIDDLE_MIN = 360; // khớp min-w của khung chat ở giữa
  const SECOND_COL_MIN = 420; // bố cục 2 cột: chỗ tối thiểu cho khung chat / danh sách (ô nhập + thanh lọc)
  const GAP = 12; // gap-3
  const { ref: pageColRef, handleProps: pageColHandleProps, dragging: pageColDragging } = useResizableWidth({
    min: 240,
    max: 480,
    default: 317,
    storageKey: "fb-automator.chat.pagelist-width",
    side: "right",
    getAvailableMax: (el) => {
      const row = el.parentElement;
      if (!row) return Infinity;
      if (row.children.length >= 3) {
        // 3 cột: chừa chỗ cho khung giữa (min) + cột Hội thoại hiện tại
        const convW = row.lastElementChild?.getBoundingClientRect().width ?? 440;
        return row.clientWidth - convW - MIDDLE_MIN - GAP * 2;
      }
      // 2 cột: chừa đủ chỗ cho cột thứ hai (khung chat / danh sách) khỏi bị cắt nội dung
      return row.clientWidth - SECOND_COL_MIN - GAP;
    },
  });
  const {
    ref: convColRef,
    handleProps: convColHandleProps,
    dragging: convColDragging,
    reclamp: reclampConvCol,
  } = useResizableWidth({
    min: 320,
    max: 680,
    default: 440,
    storageKey: "fb-automator.chat.convlist-width",
    side: "left",
    getAvailableMax: (el) => {
      const row = el.parentElement;
      if (!row) return Infinity;
      const pageW = row.firstElementChild?.getBoundingClientRect().width ?? 317;
      return row.clientWidth - pageW - MIDDLE_MIN - GAP * 2;
    },
  });

  // Đổi bố cục (mở/đóng chi tiết, vào/ra chế độ 1 cột) -> số cột đổi nhưng bề rộng hàng không đổi,
  // nên ResizeObserver không kích hoạt; phải chủ động kẹp lại cột Hội thoại cho vừa chỗ trống mới.
  useEffect(() => {
    reclampConvCol();
  }, [reclampConvCol, activeConversationId, openedNotificationId, compact]);

  // Có panel giữa (khung chat / chi tiết thông báo) hay không
  const detailPanel = activeConversation ? (
    <ChatWindow
      key={activeConversation.id}
      conversation={activeConversation}
      pageName={pagesById[activeConversation.pageId]?.name}
      messages={messagesByConversation[activeConversation.id]}
      onSend={(payload) => handleSend(activeConversation.id, payload)}
      onRetry={(message) => deliver(activeConversation.id, message)}
      onReact={(messageId, emoji) => {
        const currentList = messagesByConversation[activeConversation.id] || [];
        const targetMsg = currentList.find((m) => m.id === messageId) || null;
        const nextEmoji = targetMsg?.reaction === emoji ? null : emoji;
        setThread(activeConversation.id, (list) =>
          list.map((m) => (m.id === messageId ? { ...m, reaction: nextEmoji } : m)),
        );
        if (!isMock) {
          const apiMsgId = targetMsg?.facebookMessageId || messageId;
          reactToMessage(activeConversation.id, apiMsgId, nextEmoji).catch((err) => {
            console.error("[reactToMessage Error]", err);
          });
        }
      }}
      onToggleStar={() => handleToggleStar(activeConversation)}
      onToggleTag={(tagId) => handleToggleTag(activeConversation, tagId)}
      onMarkUnread={() => {
        updateConversation(activeConversation.id, { unread: true });
        if (!isMock) markConversationUnread(activeConversation.id).catch(() => {});
        setActiveConversationId(null);
      }}
      onClose={() => setActiveConversationId(null)}
      // Bố cục hẹp: chi tiết thay chỗ danh sách -> cần nút quay lại
      onBack={compact ? () => setActiveConversationId(null) : undefined}
    />
  ) : openedNotification ? (
    <NotificationDetail
      key={openedNotification.id}
      notification={openedNotification}
      page={pagesById[openedNotification.pageId]}
      pageName={pagesById[openedNotification.pageId]?.name}
      onBack={() => setOpenedNotificationId(null)}
    />
  ) : null;

  // Một bản PageList dùng chung cho cột cố định (1 cột drill-down hoặc 2 cột)
  const pageListEl = (className, onPicked) => (
    <PageList
      className={className}
      pages={visiblePages}
      total={totalPages}
      activePageId={activePageId}
      onSelectPage={(id) => {
        setActivePageId(id);
        setActiveConversationId(null);
        setOpenedNotificationId(null);
        onPicked?.();
      }}
      search={search}
      onSearchChange={setSearch}
      onReset={() => setResetConfirmOpen(true)}
      resetting={resetting}
      onOpenTokenModal={() => setTokenModalOpen(true)}
      accountOptions={accountOptions}
      selectedAccount={selectedAccount}
      onSelectAccount={(val) => {
        setSelectedAccount(val);
        setActivePageId(null);
        setActiveConversationId(null);
        setOpenedNotificationId(null);
      }}
      pushEnabled={chatPush.enabled}
      pushBusy={chatPush.busy}
      onTogglePush={chatPush.togglePush}
      loading={loading}
      chatStatus={chatStatus}
    />
  );

  // Một bản ConversationList dùng chung; đổi className tuỳ 2 cột hay 3 cột
  const conversationList = (extraClass, onBack) => (
    <ConversationList
      className={extraClass}
      loading={loading}
      onBack={onBack}
      tab={tab}
      onTabChange={setTab}
      filter={filter}
      onFilterChange={setFilter}
      starOnly={starOnly}
      onToggleStar={() => setStarOnly((v) => !v)}
      selectedTag={selectedTag}
      onSelectTag={setSelectedTag}
      sort={sort}
      onSortChange={setSort}
      conversations={visibleConversations}
      notifications={notifications}
      totalNotifications={notifMeta.total}
      notificationCounts={notifMeta.unreadCounts}
      notificationTypeCounts={notifMeta.typeCounts}
      notificationsLoading={notificationsLoading}
      onLoadMoreNotifications={loadMoreNotifications}
      hasMoreNotifications={notifMeta.page < notifMeta.totalPages}
      loadingMoreNotifications={loadingMoreNotif}
      pagesById={pagesById}
      activeConversationId={activeConversationId}
      onSelectConversation={selectConversation}
      notificationType={notificationType}
      onNotificationTypeChange={setNotificationType}
      notificationFilter={notificationFilter}
      onNotificationFilterChange={setNotificationFilter}
      onOpenNotification={openNotification}
    />
  );

  return (
    <div className="h-full min-h-[520px] flex flex-col gap-2">
      {/* #7: báo lỗi tải dữ liệu rõ ràng + nút thử lại (thay vì im lặng trả rỗng) */}
      {loadError && !loading && (
        <div className="shrink-0 flex items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-sm text-amber-700">
          <span className="min-w-0 truncate" title={loadError}>{friendlyFbError(loadError)}</span>
          <button
            type="button"
            onClick={reload}
            className="shrink-0 rounded-md border border-amber-300 bg-white px-3 py-1 text-xs font-semibold text-amber-700 hover:bg-amber-100"
          >
            Thử lại
          </button>
        </div>
      )}
      <div ref={rowRef} className="relative flex-1 min-h-0 min-w-0 flex gap-3 overflow-hidden">
        {compact ? (
          // Bố cục 1 cột: Danh sách Page -> Hội thoại/Thông báo -> Chi tiết (mỗi cấp có nút quay lại)
          detailPanel ? (
            detailPanel
          ) : compactShowList ? (
            conversationList("flex-1 min-w-0", () => setCompactShowList(false))
          ) : (
            pageListEl("flex-1 min-w-0 w-auto", () => setCompactShowList(true))
          )
        ) : !detailPanel ? (
          // Chưa mở chi tiết: 2 cột như Figma — Page (kéo đổi độ rộng) + Hội thoại giãn đầy
          <>
            <div ref={pageColRef} style={{ width: 317 }} className="relative shrink-0 h-full">
              {pageListEl("w-full")}
              <ResizeHandle handleProps={pageColHandleProps} dragging={pageColDragging} side="right" />
            </div>
            {conversationList("flex-1 min-w-0")}
          </>
        ) : (
          // Đang mở chi tiết: ẩn cột Page, chỉ còn nút icon mở sheet -> nhường chỗ cho nội dung
          <>
            <div className="shrink-0 pt-1">
              <PageSwitcher
                pages={visiblePages}
                total={totalPages}
                activePageId={activePageId}
                activePage={activePageId ? pagesById[activePageId] : null}
                onSelectPage={(id) => {
                  setActivePageId(id);
                  setActiveConversationId(null);
                  setOpenedNotificationId(null);
                }}
                search={search}
                onSearchChange={setSearch}
                onReset={() => setResetConfirmOpen(true)}
                resetting={resetting}
                loading={loading}
                chatStatus={chatStatus}
              />
            </div>

            {/* Cột trái: chi tiết (chiếm phần còn lại) */}
            {detailPanel}

            {/* Cột phải: Hội thoại & Thông báo — cố định, kéo đổi độ rộng ở mép trái */}
            <div ref={convColRef} style={{ width: 440 }} className="relative shrink-0 h-full">
              <ResizeHandle handleProps={convColHandleProps} dragging={convColDragging} side="left" />
              {conversationList("w-full")}
            </div>
          </>
        )}

      </div>

      {/* #4: xác nhận trước khi xoá/đồng bộ lại toàn bộ dữ liệu chat */}
      {resetConfirmOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4"
          role="dialog"
          aria-modal="true"
          onClick={() => setResetConfirmOpen(false)}
        >
          <div
            className="w-full max-w-sm rounded-xl bg-white p-5 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 className="text-base font-bold text-slate-900">Xóa trắng dữ liệu chat?</h3>
            <p className="mt-2 text-sm leading-5 text-slate-600">
              Thao tác này sẽ <strong>xoá trắng toàn bộ</strong> Page, hội thoại, tin nhắn và thông báo đã lưu và <strong>không tự động tải lại</strong>. Sau khi xóa, bạn có thể bấm <strong>Cấp Token &amp; Lấy Page</strong> để nạp lại theo từng tài khoản.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setResetConfirmOpen(false)}
                className="rounded-md border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-50"
              >
                Huỷ
              </button>
              <button
                type="button"
                onClick={confirmReset}
                className="rounded-md bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700"
              >
                Xóa trắng
              </button>
            </div>
          </div>
        </div>
      )}
      <AccountTokenModal
        open={tokenModalOpen}
        onOpenChange={setTokenModalOpen}
        onSynced={async ({ facebookUserId } = {}) => {
          const refreshChat = async () => {
            invalidate("/api/facebook/pages");
            invalidate("/api/facebook/conversations");
            invalidate("/api/facebook/notifications");
            invalidate("/api/facebook/status");
            const q = notifQueryRef.current || notifQuery;
            const qKey = `${q.facebookUserId || ""}|${q.pageId || ""}|${q.type}|${q.filter}`;
            const data = await fetchAll(q);
            applyData({ ...data, n: { ...data.n, forKey: qKey } });
          };
          try {
            await refreshChat();
            if (facebookUserId) {
              setSelectedAccount(String(facebookUserId));
              setActivePageId(null);
            }
          } catch {
            /* ignore */
          }
          // Tự động làm mới nhẹ mỗi 2.5s trong lúc backend đồng bộ hội thoại/tin nhắn nền (tối đa 25s)
          let ticks = 0;
          const timer = setInterval(async () => {
            ticks += 1;
            try {
              const st = await getSyncStatus();
              await refreshChat();
              if (!st?.syncing || ticks >= 10) clearInterval(timer);
            } catch {
              clearInterval(timer);
            }
          }, 2500);
        }}
      />
    </div>
  );
}
