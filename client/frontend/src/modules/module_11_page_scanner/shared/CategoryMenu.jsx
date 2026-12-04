"use client";
import React, { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MoreVertical, Pencil, Trash2 } from "lucide-react";
export function CategoryMenuPopup({ anchorRef, onClose, onEdit, onDelete, editLabel = "Sửa danh mục", deleteLabel = "Xóa danh mục" }) {
  const menuRef = useRef(null);
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    const place = () => {
      const r = anchorRef.current?.getBoundingClientRect();
      if (!r) return;
      const vw = document.documentElement.clientWidth;
      const vh = document.documentElement.clientHeight;
      const w = menuRef.current?.offsetWidth || 176;
      const h = menuRef.current?.offsetHeight || 76;
      const below = r.bottom + 4 + h <= vh;
      const left = Math.min(Math.max(8, r.right - w), vw - w - 8);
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
      style={{ top: pos?.top ?? 0, left: pos?.left ?? 0, visibility: pos ? "visible" : "hidden" }}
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