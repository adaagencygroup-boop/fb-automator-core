"use client";
import dynamic from "next/dynamic";
const EmojiPicker = dynamic(() => import("emoji-picker-react"), {
  ssr: false,
  loading: () => (
    <p className="flex h-[380px] w-80 items-center justify-center text-xs text-slate-400">
      Đang tải biểu tượng...
    </p>
  ),
});
export default function EmojiPickerPanel({ onPick }) {
  return (
    <EmojiPicker
      onEmojiClick={(data) => onPick(data.emoji)}
      emojiStyle="native"
      theme="light"
      lazyLoadEmojis
      width={320}
      height={380}
      searchPlaceholder="Tìm biểu tượng..."
      previewConfig={{ showPreview: false }}
      style={{ border: "none", fontFamily: "inherit" }}
    />
  );
}