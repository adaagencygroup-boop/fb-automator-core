const zaloPhone = (process.env.NEXT_PUBLIC_SUPPORT_ZALO || "0886291909").replace(/\D/g, "");
const telegramHandle = (process.env.NEXT_PUBLIC_SUPPORT_TELEGRAM || "admin_support").replace(/^@/, "");
const qrPlaceholder = (text, bg, fg) =>
  `https://placehold.co/224x224/${bg}/${fg}/png?text=${encodeURIComponent(text)}&font=roboto`;
const formatPhone = (p) => (p.length === 10 ? `${p.slice(0, 4)}.${p.slice(4, 7)}.${p.slice(7)}` : p);
export const SUPPORT = {
  zalo: {
    phone: zaloPhone,
    display: formatPhone(zaloPhone),
    url: `https://zalo.me/${zaloPhone}`,
    qrImage: process.env.NEXT_PUBLIC_SUPPORT_ZALO_QR || qrPlaceholder("QR Zalo", "EFF6FF", "1E40AF"),
  },
  telegram: {
    handle: telegramHandle,
    display: `@${telegramHandle}`,
    url: `https://t.me/${telegramHandle}`,
    qrImage: process.env.NEXT_PUBLIC_SUPPORT_TELEGRAM_QR || qrPlaceholder("QR Telegram", "ECFEFF", "0891B2"),
  },
};