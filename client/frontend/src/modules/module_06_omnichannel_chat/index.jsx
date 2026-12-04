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
async function fetchAll(notifQuery) {
  const [p, c, n, status] = await Promise.all([
    getChatPages(),
    getConversations(),
    getNotifications(notifQuery),
    getChatStatus(),
  ]);
  return { p, c, n, status };
}
const COMPACT_LAYOUT_WIDTH = 760;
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
  const [notifMeta, setNotifMeta] = useState({
    unreadCounts: {}, pageUnread: {}, page: 1, totalPages: 1, forKey: null,
  });
  const [loadingMoreNotif, setLoadingMoreNotif] = useState(false);
  const [isMock, setIsMock] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [chatStatus, setChatStatus] = useState(null);
  const [resetting, setResetting] = useState(false);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const [selectedAccount, setSelectedAccount] = useState("ALL");
  const [compactShowList, setCompactShowList] = useState(false);
  const [activePageId, setActivePageId] = useState(null);
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState("conversations");
  const [filter, setFilter] = useState("all");
  const [starOnly, setStarOnly] = useState(false);
  const [selectedTag, setSelectedTag] = useState(null);
  const [sort, setSort] = useState("newest");
  const [activeConversationId, setActiveConversationId] = useState(null);
  const [openedNotificationId, setOpenedNotificationId] = useState(null);
  const [notificationType, setNotificationType] = useState("interaction");
  const [notificationFilter, setNotificationFilter] = useState("all");
  const [messagesByConversation, setMessagesByConversation] = useState({});
  const loadingMessages = useRef(new Set());
  const activeConvRef = useRef(null);
  const tabRef = useRef("conversations");
  const seenPushKeysRef = useRef(new Set());
  const wsOpenRef = useRef(false);
  const notifQueryRef = useRef(null);
  const pagesRef = useRef([]);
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
        setActivePageId((cur) => (cur && cur !== String(payload.pageId) ? null : cur));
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
    setLoadError(p.error || c.error || "");
    if (status) setChatStatus(status);
    setLoading(false);
  };
  const failData = (err) => {
    setLoadError(err?.message || "Không tải được dữ liệu");
    setLoading(false);
  };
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
  }, []);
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
  const notificationsLoading = loading || notifMeta.forKey !== notifQueryKey;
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
  useEffect(() => {
    let destroyed = false;
    const handleWsMessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.type === "message" && payload.data) {
          const msgData = payload.data;
          const convId = `${msgData.page_id}_${msgData.sender_id}`;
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
          setMessagesByConversation((all) => {
            const currentList = all[convId] || [];
            if (currentList.some((m) => m.id === incomingMsg.id)) return all;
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
          window.dispatchEvent(new CustomEvent("fb_new_notification", { detail: payload.data }));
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
    const isTauri =
      typeof window !== "undefined" &&
      Boolean(window.__TAURI_INTERNALS__ || window.__TAURI__ || window.location?.hostname === "tauri.localhost");
    const host = isTauri ? "127.0.0.1" : (typeof window !== "undefined" ? window.location.hostname : "127.0.0.1");
    const proto = isTauri
      ? "ws:"
      : (typeof window !== "undefined" && window.location.protocol === "https:" ? "wss:" : "ws:");
    const localWsUrl = `${proto}//${host}:28129/api/facebook/ws/all`;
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
    } finally {
      setResetting(false);
      setLoading(false);
    }
  };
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
  useEffect(() => {
    if (!activeConversationId) return;
    const interval = setInterval(() => {
      if (wsOpenRef.current) return;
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
  useEffect(() => {
    const refreshConversations = () => {
      if (wsOpenRef.current) return;
      getConversations({}, { fresh: true }).then((res) => {
        if (res?.conversations && res.conversations.length > 0) {
          setConversations((prev) => {
            const newMap = new Map(res.conversations.map((c) => [c.id, c]));
            return prev.map((c) => {
              const fresh = newMap.get(c.id);
              if (fresh) {
                newMap.delete(c.id);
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
    setOpenedNotificationId(null);
    setActiveConversationId(id);
    updateConversation(id, { unread: false });
    if (!isMock) markConversationRead(id).catch(() => {});
    loadMessages(id);
  };
  const deliver = (conversationId, message) => {
    if (isMock) return;
    patchMessage(conversationId, message.id, { status: "sending" });
    sendMessage(conversationId, { text: message.text, attachment: message.attachment, replyToId: message.replyTo?.id })
      .then((res) =>
        patchMessage(conversationId, message.id, {
          status: undefined,
          ...(res?.message_id ? { facebookMessageId: res.message_id } : {}),
        }),
      )
      .catch(() => patchMessage(conversationId, message.id, { status: "failed" }));
  };
  const handleSend = (conversationId, { text, attachment, attachments, replyTo }) => {
    const attList = attachments && attachments.length > 0 ? attachments : attachment ? [attachment] : [];
    if (attList.length > 0) {
      attList.forEach((att, index) => {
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
    setActiveConversationId(null);
    setOpenedNotificationId(id);
  };
  const openedNotification = notifications.find((n) => n.id === openedNotificationId) || null;
  const { ref: rowRef, width: rowWidth } = useRowWidth();
  const compact = rowWidth > 0 && rowWidth < COMPACT_LAYOUT_WIDTH;
  const MIDDLE_MIN = 360;
  const SECOND_COL_MIN = 420;
  const GAP = 12;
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
        const convW = row.lastElementChild?.getBoundingClientRect().width ?? 440;
        return row.clientWidth - convW - MIDDLE_MIN - GAP * 2;
      }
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
  useEffect(() => {
    reclampConvCol();
  }, [reclampConvCol, activeConversationId, openedNotificationId, compact]);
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
          detailPanel ? (
            detailPanel
          ) : compactShowList ? (
            conversationList("flex-1 min-w-0", () => setCompactShowList(false))
          ) : (
            pageListEl("flex-1 min-w-0 w-auto", () => setCompactShowList(true))
          )
        ) : !detailPanel ? (
          <>
            <div ref={pageColRef} style={{ width: 317 }} className="relative shrink-0 h-full">
              {pageListEl("w-full")}
              <ResizeHandle handleProps={pageColHandleProps} dragging={pageColDragging} side="right" />
            </div>
            {conversationList("flex-1 min-w-0")}
          </>
        ) : (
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
            {detailPanel}
            <div ref={convColRef} style={{ width: 440 }} className="relative shrink-0 h-full">
              <ResizeHandle handleProps={convColHandleProps} dragging={convColDragging} side="left" />
              {conversationList("w-full")}
            </div>
          </>
        )}
      </div>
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
          }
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