import api from "@/services/api";
import { API_BASE, PUBLIC_MEDIA_BASE } from "@/config/constants";
function mediaApiUrl(path) {
  return PUBLIC_MEDIA_BASE ? `${PUBLIC_MEDIA_BASE}${path}` : path;
}
export function toUtcIso(value) {
  if (!value) return value;
  const s = String(value).trim();
  if (!s || s.endsWith("Z") || /[+-]\d{2}:?\d{2}$/.test(s)) return s;
  return `${s}Z`;
}
export function displayMediaUrl(url) {
  const s = String(url || "");
  if (!s || s.startsWith("blob:") || s.startsWith("data:")) return s;
  if (PUBLIC_MEDIA_BASE && s.startsWith(`${PUBLIC_MEDIA_BASE}/uploads/`)) return s;
  const i = s.indexOf("/uploads/");
  if (i === -1) return s;
  if (s.startsWith("/uploads/")) return `${PUBLIC_MEDIA_BASE || API_BASE}${s}`;
  return `${API_BASE}${s.slice(i)}`;
}
export function isFbCdnUrlExpired(url) {
  const s = String(url || "");
  if (!s || s.startsWith("blob:") || s.startsWith("data:")) return false;
  if (!/fbcdn\.net|fbsbx\.com/i.test(s)) return false;
  const match = s.match(/[?&]oe=([0-9a-fA-F]+)/);
  if (!match) return false;
  const expiryMs = parseInt(match[1], 16) * 1000;
  if (!Number.isFinite(expiryMs)) return false;
  return expiryMs <= Date.now() + 60_000;
}
export function fileNameFromUrl(url) {
  const path = String(url || "").split(/[?#]/)[0];
  let base = path.slice(path.lastIndexOf("/") + 1);
  if (!base) return "";
  try {
    base = decodeURIComponent(base);
  } catch {
  }
  if (/^fb_incoming_[0-9a-f]{16,}(\.|$)/i.test(base)) return "";
  return base.replace(/^\d{9,}_/, "");
}
const ATTACHMENT_LINE = /^\[(image|sticker|audio|video|file)\]\s+(\S.*)$/;
const FB_STICKER_URL_RE = /t39\.1997-6|\/stickers?\//i;
export function parseAttachmentText(raw) {
  const value = String(raw || "");
  const lines = value.split("\n");
  const attachments = [];
  let cutIndex = lines.length;
  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const trimmed = lines[i].trim();
    if (!trimmed) {
      if (attachments.length > 0) break;
      cutIndex = i;
      continue;
    }
    const matched = trimmed.match(ATTACHMENT_LINE);
    if (!matched) break;
    const [, rawType, rawUrl] = matched;
    const url = rawUrl.trim();
    const isSticker = rawType === "sticker" || (rawType === "image" && FB_STICKER_URL_RE.test(url));
    const type = rawType === "sticker" ? "image" : rawType;
    attachments.unshift({
      type,
      isSticker,
      url,
      name: type === "audio" ? "Voice clip" : fileNameFromUrl(url),
    });
    cutIndex = i;
  }
  if (attachments.length === 0) return { text: value, attachment: null, attachments: [] };
  return {
    text: lines.slice(0, cutIndex).join("\n").trim(),
    attachment: attachments[0],
    attachments,
  };
}
const ATTACHMENT_LABELS = {
  image: "[Hình ảnh]",
  sticker: "[Nhãn dán]",
  audio: "[Tin nhắn thoại]",
  video: "[Video]",
  file: "[Tệp đính kèm]",
};
export const attachmentLabel = (type) => ATTACHMENT_LABELS[type] || ATTACHMENT_LABELS.file;
export function messagePreview(raw) {
  const { text, attachment } = parseAttachmentText(raw);
  if (text) return text;
  if (!attachment) return "";
  if (attachment.isSticker) return ATTACHMENT_LABELS.sticker;
  if (attachment.type === "file" && attachment.name) return `[Tệp] ${attachment.name}`;
  return attachmentLabel(attachment.type);
}
export function formatConversationSnippet(raw, isOutbound, customerName) {
  let snippet = messagePreview(raw);
  if (!snippet) return "";
  if (snippet.startsWith("Bạn: ")) {
    snippet = snippet.slice(5).trim();
  }
  const custPrefix = customerName ? `${customerName}: ` : "";
  if (custPrefix && snippet.startsWith(custPrefix)) {
    snippet = snippet.slice(custPrefix.length).trim();
  }
  if (isOutbound) {
    return `Bạn: ${snippet}`;
  }
  return snippet;
}
export function friendlyFbError(message) {
  const m = String(message || "");
  if (/token expired|revoked|session has expired|error validating access token|invalid oauth access token|authentication failed/i.test(m)) {
    return "Token Facebook đã hết hạn hoặc bị thu hồi. Hãy đồng bộ lại token cho tài khoản ở Quản lý tài khoản rồi thử lại.";
  }
  if (/econnrefused|local engine|không thể kết nối|network error|timeout/i.test(m)) {
    return "Không kết nối được Local Engine. Hãy kiểm tra Engine đã bật chưa rồi thử lại.";
  }
  return m || "Đã xảy ra lỗi. Vui lòng thử lại.";
}
export async function getChatPages(facebookUserId = null) {
  try {
    const params = facebookUserId ? { facebook_user_id: facebookUserId } : {};
    const res = await api.get("/api/facebook/pages", { params });
    const raw = Array.isArray(res) ? res : res?.pages || [];
    const pages = raw.map((p) => ({
      id: String(p.page_id),
      name: p.page_name,
      avatar: p.avatar_url || null,
      unread: 0,
      facebookUserId: p.facebook_user_id,
      accountName: p.account_name || null,
      accountUid: p.account_uid || null,
      status: p.status || "active",
    }));
    return { pages, total: pages.length, isMock: false };
  } catch (error) {
    console.warn("[getChatPages] Lỗi tải danh sách Page từ Backend:", error.message);
    return { pages: [], total: 0, isMock: false, error: error.message || "Không tải được danh sách Page" };
  }
}
export async function getChatStatus() {
  try {
    const res = await api.get("/api/facebook/status");
    return res || { has_accounts: false, accounts_count: 0, has_pages: false, pages_count: 0 };
  } catch (error) {
    console.warn("[getChatStatus] Lỗi kiểm tra trạng thái tài khoản:", error.message);
    return { has_accounts: false, accounts_count: 0, has_pages: false, pages_count: 0 };
  }
}
export async function getConversations(params = {}, { fresh = false } = {}) {
  try {
    const res = await api.get("/api/facebook/conversations", { params, fresh });
    const raw = Array.isArray(res) ? res : res?.conversations || [];
    const conversations = raw.map((c) => {
      const tagsArr = Array.isArray(c.tags)
        ? c.tags
        : typeof c.tags === "string" && c.tags
        ? c.tags.split(",").map((t) => t.trim()).filter(Boolean)
        : [];
      const custName = c.customer_name || `KH ${String(c.sender_id).slice(0, 8)}`;
      const isOutbound = c.direction === "outbound" || Boolean(c.is_replied);
      const formattedSnippet = formatConversationSnippet(c.last_message, isOutbound, custName);
      return {
        id: `${c.page_id}_${c.sender_id}`,
        pageId: String(c.page_id),
        pageName: c.page_name,
        customer: String(c.sender_id),
        customerName: custName,
        avatar: c.avatar_url || null,
        lastMessage: formattedSnippet,
        direction: c.direction || (isOutbound ? "outbound" : "inbound"),
        updatedAt:
          toUtcIso(c.created_at) ||
          (c.timestamp ? new Date(c.timestamp).toISOString() : new Date().toISOString()),
        unread: !c.is_read,
        replied: Boolean(c.is_replied),
        starred: Boolean(c.is_starred),
        tags: tagsArr,
      };
    });
    return { conversations, isMock: false };
  } catch (error) {
    console.warn("[getConversations] Lỗi tải hội thoại từ Backend:", error.message);
    return { conversations: [], isMock: false, error: error.message || "Không tải được hội thoại" };
  }
}
export const NOTIFICATIONS_PAGE_SIZE = 25;
const notificationType = (raw) => (raw === "comment" ? "comment" : "interaction");
export function mapNotification(n) {
  return {
    id: String(n.id || n.facebook_notification_id),
    rawId: String(n.facebook_notification_id || n.id || ""),
    actor: n.from_user_name || "Khách hàng",
    text: n.title || "",
    createdAt: n.created_time || new Date().toISOString(),
    unread: n.unread !== undefined ? Boolean(n.unread) : true,
    replied: Boolean(n.is_replied),
    pageId: String(n.page_id),
    type: notificationType(n.notification_type),
    link: n.link || "",
  };
}
export async function getNotifications({
  pageId = null,
  type = null,
  filter = null,
  page = 1,
  pageSize = NOTIFICATIONS_PAGE_SIZE,
  facebookUserId = null,
} = {}) {
  try {
    const params = { page, page_size: pageSize };
    if (pageId) params.page_id = pageId;
    if (type) params.notification_type = type;
    if (filter && filter !== "all") params.filter = filter;
    if (facebookUserId) params.facebook_user_id = facebookUserId;
    const res = await api.get("/api/facebook/notifications", { params });
    const raw = Array.isArray(res) ? res : res?.items || res?.notifications || [];
    return {
      notifications: raw.map(mapNotification),
      unreadCounts: res?.unread_counts || {},
      typeCounts: res?.type_counts || {},
      pageUnread: res?.page_unread || {},
      total: Number(res?.total ?? raw.length) || 0,
      page: Number(res?.page ?? page) || 1,
      totalPages: Number(res?.total_pages ?? 1) || 1,
      isMock: false,
    };
  } catch (error) {
    console.warn("[getNotifications] Lỗi tải thông báo từ Backend:", error.message);
    return {
      notifications: [], unreadCounts: {}, typeCounts: {}, pageUnread: {},
      total: 0, page: 1, totalPages: 1,
      isMock: false, error: error.message || "Không tải được thông báo",
    };
  }
}
export async function getMessages(conversationId, { fresh = false } = {}) {
  try {
    const parts = String(conversationId || "").split("_");
    const page_id = parts[0] || "";
    const sender_id = parts.slice(1).join("_") || "";
    const res = await api.get("/api/facebook/messages", {
      params: { page_id, sender_id },
      fresh,
    });
    const raw = Array.isArray(res) ? res : res?.messages || [];
    const messages = raw.map((m) => {
      const { text, attachment, attachments } = parseAttachmentText(m.text);
      return {
        id: String(m.id || m.facebook_message_id),
        facebookMessageId: m.facebook_message_id || null,
        direction: m.direction === "outbound" ? "out" : "in",
        text,
        attachment,
        attachments,
        createdAt:
          (m.timestamp ? new Date(m.timestamp).toISOString() : (toUtcIso(m.created_at) || new Date().toISOString())),
        reaction: m.reactions || null,
        status: m.direction === "outbound" ? (m.is_read ? "seen" : "sent") : undefined,
        isRead: Boolean(m.is_read),
      };
    });
    return { messages, isMock: false };
  } catch (error) {
    console.warn("[getMessages] Lỗi tải tin nhắn từ Backend:", error.message);
    return { messages: [], isMock: false, error: error.message || "Không tải được tin nhắn" };
  }
}
export async function sendMessage(conversationId, payload) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const recipient_id = parts.slice(1).join("_") || "";
  if (payload.attachment?.file) {
    const form = new FormData();
    form.append("page_id", page_id);
    form.append("recipient_id", recipient_id);
    form.append("attachment_type", payload.attachment.type || "file");
    if (payload.replyToId) form.append("reply_to_message_id", payload.replyToId);
    form.append("file", payload.attachment.file, payload.attachment.name || payload.attachment.file.name);
    const res = await api.post("/api/facebook/send-attachment", form, {
      headers: { "Content-Type": undefined },
    });
    return { success: true, message: { status: undefined, id: res?.data?.message_id }, url: res?.url };
  }
  if (payload.attachment?.url && !String(payload.attachment.url).startsWith("blob:")) {
    const form = new FormData();
    form.append("page_id", page_id);
    form.append("recipient_id", recipient_id);
    form.append("attachment_type", payload.attachment.type || "image");
    form.append("url", payload.attachment.url);
    if (payload.replyToId) form.append("reply_to_message_id", payload.replyToId);
    const res = await api.post("/api/facebook/send-attachment-url", form, {
      headers: { "Content-Type": undefined },
    });
    return { success: true, message: { status: undefined, id: res?.data?.message_id } };
  }
  const res = await api.post("/api/facebook/send-reply", {
    page_id,
    recipient_id,
    text: payload.text || "",
    reply_to_message_id: payload.replyToId || null,
  });
  return { success: true, message: { status: undefined, id: res?.data?.message_id } };
}
export async function setConversationStarred(conversationId, starred) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const customer_psid = parts.slice(1).join("_") || "";
  return api.post("/api/facebook/conversations/star", {
    page_id,
    customer_psid,
    is_starred: Boolean(starred),
  });
}
export async function setConversationTags(conversationId, tags) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const customer_psid = parts.slice(1).join("_") || "";
  const tagsStr = Array.isArray(tags) ? tags.join(", ") : String(tags || "");
  return api.post("/api/facebook/conversations/tag", {
    page_id,
    customer_psid,
    tags: tagsStr,
  });
}
export async function reactToMessage(conversationId, messageId, reaction) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const recipient_id = parts.slice(1).join("_") || "";
  return api.post(`/api/facebook/messages/${messageId}/react`, {
    page_id,
    recipient_id,
    reaction,
  });
}
export async function markConversationRead(conversationId) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const sender_id = parts.slice(1).join("_") || "";
  return api.put(`/api/facebook/conversations/${page_id}/${sender_id}/read`);
}
export async function markConversationUnread(conversationId) {
  const parts = String(conversationId || "").split("_");
  const page_id = parts[0] || "";
  const sender_id = parts.slice(1).join("_") || "";
  return api.put(`/api/facebook/conversations/${page_id}/${sender_id}/unread`);
}
export async function markNotificationRead(notifId) {
  return api.put(`/api/facebook/notifications/${notifId}/read`);
}
export async function resyncChatData() {
  return api.post("/api/facebook/reset").catch((err) => ({
    success: false,
    error: err?.message || "Reset dữ liệu thất bại",
  }));
}
export async function getSyncStatus() {
  try {
    const res = await api.get("/api/facebook/sync-status");
    return res || { syncing: false, queue_size: 0 };
  } catch {
    return { syncing: false, queue_size: 0 };
  }
}
export async function syncByToken(accessToken) {
  return api.post("/api/facebook/sync-by-token", { access_token: accessToken });
}
export async function syncChatPagesByAccount(accountUid) {
  return api.post("/api/facebook/sync-by-account", { account_uid: String(accountUid) });
}
export async function getPushVapidKey() {
  return api.get("/api/facebook/push/vapid-key");
}
export async function subscribePush(payload) {
  return api.post("/api/facebook/push/subscribe", payload);
}
export async function unsubscribePush(endpoint) {
  return api.post("/api/facebook/push/unsubscribe", { endpoint });
}
export function postIdFromNotification(notification) {
  if (!notification) return "";
  const pageId = String(notification.pageId || notification.page_id || "");
  const rawId = String(notification.facebookNotificationId || notification.rawId || notification.id || "");
  if (pageId) {
    const escaped = pageId.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const m = rawId.match(new RegExp(`${escaped}_(\\d+)`));
    if (m) return `${pageId}_${m[1]}`;
  }
  const link = String(notification.link || "");
  const pair = link.match(/(\d+_\d+)/);
  if (pair) return pair[1];
  const story = link.match(/story_fbid=(\d+)/) || link.match(/\/posts\/(\d+)/) || link.match(/\/(\d+)(?:[/?]|$)/);
  if (story) return pageId ? `${pageId}_${story[1]}` : story[1];
  return "";
}
export async function getPostDetails(postId, pageId, order, { fresh = false } = {}) {
  const params = { page_id: pageId };
  if (order) params.order = order;
  const res = await api.get(`/api/facebook/posts/${encodeURIComponent(postId)}`, { params, fresh });
  return res || {};
}
export const COMMENT_SORTS = [
  { value: "reverse_chronological", label: "Mới nhất" },
  { value: "chronological", label: "Cũ nhất" },
];
export const DEFAULT_COMMENT_SORT = COMMENT_SORTS[0].value;
export async function getPostComments(postId, pageId, { order, after, limit } = {}) {
  const params = { page_id: pageId };
  if (order) params.order = order;
  if (after) params.after = after;
  if (limit) params.limit = limit;
  const res = await api.get(`/api/facebook/posts/${encodeURIComponent(postId)}/comments`, { params });
  return res || {};
}
export async function getPostReactions(postId, pageId, { type, after, limit } = {}) {
  const params = { page_id: pageId };
  if (type && type !== "all") params.type = String(type).toUpperCase();
  if (after) params.after = after;
  if (limit) params.limit = limit;
  const res = await api.get(`/api/facebook/posts/${encodeURIComponent(postId)}/reactions`, { params });
  return res || {};
}
export async function getCommentReplies(commentId, pageId, { after, limit } = {}) {
  const params = { page_id: pageId };
  if (after) params.after = after;
  if (limit) params.limit = limit;
  const res = await api.get(`/api/facebook/posts/${encodeURIComponent(commentId)}/replies`, { params });
  return res || {};
}
export async function replyToComment(objectId, pageId, text, attachmentUrl) {
  return api.post(`/api/facebook/comments/${encodeURIComponent(objectId)}/reply`, {
    page_id: pageId,
    text,
    attachment_url: attachmentUrl || null,
  });
}
export async function uploadMedia(file) {
  const form = new FormData();
  form.append("file", file);
  const res = await api.post(mediaApiUrl("/api/facebook/upload-media"), form, {
    headers: { "Content-Type": undefined },
  });
  return res?.url;
}
export async function refreshMessageMedia(messageId) {
  return api.post(`/api/facebook/messages/${encodeURIComponent(messageId)}/refresh-media`);
}
export async function privateReplyToComment(commentId, pageId, text) {
  return api.post(`/api/facebook/comments/${encodeURIComponent(commentId)}/private-reply`, {
    page_id: pageId,
    text,
  });
}
export async function hideComment(commentId, pageId, isHidden = true) {
  return api.post(`/api/facebook/comments/${encodeURIComponent(commentId)}/hide`, {
    page_id: pageId,
    is_hidden: isHidden,
  });
}
export async function deleteComment(commentId, pageId) {
  return api.delete(`/api/facebook/comments/${encodeURIComponent(commentId)}`, {
    params: { page_id: pageId },
  });
}
export async function setPostLike(postId, pageId, liked = true) {
  return api.post(`/api/facebook/posts/${encodeURIComponent(postId)}/like`, {
    page_id: pageId,
    liked,
  });
}
export async function reactToComment(commentId, pageId, reaction = "LIKE", liked = true) {
  return api.post(`/api/facebook/comments/${encodeURIComponent(commentId)}/react`, {
    page_id: pageId,
    reaction,
    liked,
  });
}