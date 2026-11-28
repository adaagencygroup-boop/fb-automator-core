"use client";

import React, { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreVertical, Pencil, Trash2 } from "lucide-react";

/**
 * Menu thả xuống nổi (portal, position: fixed) bám theo nút ⋮ của thẻ danh mục:
 * không đẩy giãn thẻ, không bị cột trái (overflow) cắt mất. Đóng khi bấm ra ngoài / Esc / đổi cỡ cửa sổ.
 * Dùng chung cho danh mục page, follower (module 11) và profile (module 13).
 */
export function CategoryMenuPopup({ anchorRef, onClose, onEdit, onDelete, editLabel = "Sửa danh mục", deleteLabel = "Xóa danh mục" }) {
  const menuRef = useRef(null);
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    const place = () => {
      const r = anchorRef.current?.getBoundingClientRect();
      if (!r) return;
      // clientWidth/Height = vùng nhìn thấy, KHÔNG tính thanh cuộn (innerWidth tính cả → menu lệch so với nút ⋮)
      const vw = document.documentElement.clientWidth;
      const vh = document.documentElement.clientHeight;
      const w = menuRef.current?.offsetWidth || 176;
      const h = menuRef.current?.offsetHeight || 76;
      const below = r.bottom + 4 + h <= vh;
      const left = Math.min(Math.max(8, r.right - w), vw - w - 8); // mép phải menu thẳng mép phải nút ⋮
      setPos((prev) => {
        const next = { top: Math.round(below ? r.bottom + 4 : r.top - 4 - h), left: Math.round(left), below };
        return prev && prev.top === next.top && prev.left === next.left ? prev : next;
      });
    };
    place();
    const onDown = (e) => {
      if (menuRef.current?.contains(e.target) || anchorRef.current?.contains(e.target)) return;
      onClose();
    };
    const onKey = (e) => e.key === "Escape" && onClose();
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", onClose);
    window.addEventListener("scroll", place, true);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("scroll", place, true);
    };
  }, [anchorRef, onClose]);
  if (typeof document === "undefined") return null;
  return createPortal(
    <div
      ref={menuRef}
      role="menu"
      // Chưa tính xong vị trí thì ẩn (không vẽ ở chỗ tạm rồi mới nhảy về đúng chỗ)
      style={{ top: pos?.top ?? 0, left: pos?.left ?? 0, visibility: pos ? "visible" : "hidden" }}
      // KHÔNG dùng animate-in / duration-*: app không có plugin animate nên chỉ còn transition-duration áp lên
      // transition-property mặc định "all" → menu trượt từ chỗ tạm (0,0) về đúng chỗ ~0,1s = bị "nhảy"
      className="fixed z-50 w-44 rounded-lg border border-[#E2E8F0] bg-white p-1 text-xs shadow-lg"
    >
      {onEdit ? (
        <button type="button" role="menuitem" onClick={onEdit} className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-[#334155] hover:bg-slate-100">
          <Pencil className="size-3.5" /> {editLabel}
        </button>
      ) : null}
      {onDelete ? (
        <button type="button" role="menuitem" onClick={onDelete} className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-[#DC2626] hover:bg-red-50">
          <Trash2 className="size-3.5" /> {deleteLabel}
        </button>
      ) : null}
    </div>,
    document.body,
  );
}

/** Nút ⋮ + menu nổi, tự quản lý trạng thái mở. Bấm mục nào thì đóng menu rồi gọi hành động. */
export function CategoryMenuButton({ label, onEdit, onDelete, className = "", revealOnHover = false, editLabel, deleteLabel }) {
  const btnRef = useRef(null);
  const [open, setOpen] = useState(false);
  const close = React.useCallback(() => setOpen(false), []);
  const run = (fn) => () => {
    setOpen(false);
    fn?.();
  };
  return (
    <>
      <button
        ref={btnRef}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className={`rounded p-1 hover:bg-slate-100 hover:text-[#334155] ${open ? "bg-slate-100 text-[#334155]" : "text-[#94A3B8]"} ${
          // Chỉ hiện khi rê chuột vào dòng (thẻ cha có class "group") / focus bàn phím; màn cảm ứng luôn hiện
          revealOnHover && !open
            ? "opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100"
            : ""
        } ${className}`}
      >
        <MoreVertical className="size-4" />
      </button>
      {open ? (
        <CategoryMenuPopup
          anchorRef={btnRef}
          onClose={close}
          onEdit={onEdit ? run(onEdit) : undefined}
          onDelete={onDelete ? run(onDelete) : undefined}
          {...(editLabel ? { editLabel } : {})}
          {...(deleteLabel ? { deleteLabel } : {})}
        />
      ) : null}
    </>
  );
}
