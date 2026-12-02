"use client";

/**
 * "Lưu vào danh sách page chung" — cùng giao diện với SaveSharedGroupModal (module 10),
 * lưu page_key vào danh mục page trong DB (page_list_categories).
 */
import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Folder, Search, PlusCircle, X, Save, Palette, Loader2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { savePagesToList, saveFollowersToList, getFollowerMemberships, getPageMemberships } from "../service";
import { MoveConflictModal } from "@/modules/module_13_profile_scan/profile-list/CategoryModals";
import { usePageLists } from "./usePageLists";
import { useActionLock } from "./useActionLock";
import { CATEGORY_COLORS } from "@/modules/module_10_group_scan/member-list/_components/CreateCategoryModal";
import { pageListColor } from "./pageListColor";
import { askConfirm } from "./askConfirm";

export default function SavePageListModal({
  isOpen,
  onClose,
  pageKeys = [],
  sourceCategoryId = null,
  sourceCategoryName = "",
  onSaved,
  kind = "page", // "follower" → pageKeys là id follower, lưu vào danh mục follower
  itemNames = null, // { [id]: tên } — hiện tên trong cảnh báo trùng danh mục
}) {
  const isFollower = kind === "follower";
  const noun = isFollower ? "follower" : "page";
  // Danh mục đang chứa các mục này → [{ id, name, color, ids }] (page: page_key, follower: id)
  const loadMemberships = async (keys) =>
    (await (isFollower ? getFollowerMemberships(keys) : getPageMemberships(keys))).map((r) => ({
      ...r,
      ids: (isFollower ? r.follower_ids : r.page_keys) || [],
    }));
  const nounTitle = isFollower ? "Follower" : "Page";
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);

  const isMove = sourceCategoryId != null;
  const { lists: categories, loading: loadingCats } = usePageLists({ enabled: isOpen, kind });
  const selectableCategories = useMemo(
    () => (isMove ? categories.filter((c) => c.id !== sourceCategoryId) : categories),
    [categories, isMove, sourceCategoryId],
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [newCatName, setNewCatName] = useState("");
  const [showNew, setShowNew] = useState(false); // ô tạo danh mục mới: ẩn, bấm tiêu đề mới hiện
  const [newColor, setNewColor] = useState(CATEGORY_COLORS[0]);
  const [saving, guardSave, savingApi] = useActionLock();
  const [conflict, setConflict] = useState(null); // follower đã nằm ở danh mục khác → chờ xác nhận
  // Danh mục nào đang chứa bao nhiêu mục trong lô này → hiện "Đã có x/n" ngay trên thẻ danh mục
  const [dupByCat, setDupByCat] = useState({});
  const pageKeysSig = pageKeys.join(",");
  useEffect(() => {
    if (!isOpen || !pageKeys.length) {
      setDupByCat({});
      return undefined;
    }
    let alive = true;
    loadMemberships(pageKeys)
      .then((rows) => {
        if (alive) setDupByCat(Object.fromEntries(rows.map((r) => [r.id, r.ids.length])));
      })
      .catch(() => alive && setDupByCat({}));
    return () => {
      alive = false;
    };
  }, [isOpen, isFollower, pageKeysSig]); // eslint-disable-line react-hooks/exhaustive-deps
  // Khi lưu thêm (!isMove), danh mục đã chứa đủ tất cả mục đang chọn thì khóa lại; khi chuyển (isMove) vẫn cho chọn để gỡ khỏi danh mục nguồn
  const isFull = (id) => !isMove && pageKeys.length > 0 && (dupByCat[id] || 0) >= pageKeys.length;

  // Mỗi lần mở: làm sạch ô nhập
  useEffect(() => {
    if (!isOpen) return;
    setSearchQuery("");
    setNewCatName("");
    setSelectedId(null);
    setShowNew(false);
    setConflict(null);
  }, [isOpen]);

  // Mặc định chọn danh mục đích đầu tiên (mới dùng gần nhất); nếu đang chuyển mà chưa có danh mục khác thì mở sẵn ô tạo mới
  useEffect(() => {
    if (!isOpen) return;
    if (!selectableCategories.length) {
      setSelectedId(null);
      if (!loadingCats && isMove) setShowNew(true);
      return;
    }
    // Ưu tiên danh mục chưa chứa đủ các follower này (tránh mặc định chọn trúng danh mục trùng)
    const fallback = selectableCategories.find((c) => !isFull(c.id)) || selectableCategories[0];
    setSelectedId((cur) =>
      cur != null && selectableCategories.some((c) => c.id === cur) && !isFull(cur) ? cur : fallback.id,
    );
  }, [isOpen, selectableCategories, loadingCats, isMove, dupByCat]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape" && !saving && !conflict) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isOpen, saving, onClose, conflict]);

  const filteredCategories = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return selectableCategories;
    return selectableCategories.filter((c) => (c.name || "").toLowerCase().includes(q));
  }, [selectableCategories, searchQuery]);

  const newInputVisible = showNew; // chỉ hiện khi người dùng bấm "HOẶC TẠO DANH MỤC MỚI"
  const typedName = newCatName.trim();
  const canSave = !saving && pageKeys.length > 0 && (typedName || selectedId != null);

  const handleConfirmSave = () => {
    if (!pageKeys.length) {
      toast.warning(isMove ? `Không có ${noun} nào để chuyển danh mục!` : `Không có ${noun} nào để lưu vào danh mục!`, {
        key: "m11-save-list",
      });
      return;
    }
    if (!typedName && selectedId == null) {
      toast.warning("Vui lòng chọn hoặc nhập tên danh mục!", { key: "m11-save-list" });
      return;
    }
    const target = typedName
      ? { categoryName: typedName, sourceCategoryId, color: newColor }
      : { categoryId: selectedId, sourceCategoryId };
    return (async () => {
      try {
        {
          // Mục đã nằm trong danh mục khác (ngoài danh mục đích & danh mục đang xem) → cảnh báo trước khi lưu
          const targetCat = typedName
            ? categories.find((c) => (c.name || "").trim().toLowerCase() === typedName.toLowerCase())
            : categories.find((c) => c.id === selectedId);
          const rows = await loadMemberships(pageKeys);
          const inTarget = rows.find((r) => targetCat && r.id === targetCat.id)?.ids || [];
          const others = rows
            .filter((r) => !(targetCat && r.id === targetCat.id) && r.id !== sourceCategoryId)
            .map((r) => ({ id: r.id, name: r.name, color: pageListColor(r), count: r.ids.length, ids: r.ids }));
          const targetName = targetCat?.name || typedName;
          if (!isMove && inTarget.length >= pageKeys.length) {
            toast.warning(
              `Tất cả ${pageKeys.length.toLocaleString("vi-VN")} ${noun} đã có trong danh mục "${targetName}" — chọn danh mục khác.`,
              { key: "m11-save-list" },
            );
            return;
          }
          if (others.length) {
            const taken = new Set([...inTarget, ...others.flatMap((r) => r.ids)]);
            const names = itemNames
              ? [...taken].map((id) => itemNames[id]).filter(Boolean)
              : [];
            setConflict({
              target,
              targetName: targetCat?.name || typedName,
              info: { others, inTarget: inTarget.length, names, total: taken.size },
            });
            return;
          }
          if (inTarget.length) {
            const rest = pageKeys.length - inTarget.length;
            const ok = await askConfirm({
              title: `${nounTitle} đã có trong danh mục`,
              description: isMove
                ? rest > 0
                  ? `${inTarget.length.toLocaleString("vi-VN")} ${noun} đã có sẵn trong "${targetName}". Chuyển thêm ${rest.toLocaleString("vi-VN")} ${noun} còn lại và gỡ cả ${pageKeys.length.toLocaleString("vi-VN")} ${noun} khỏi "${sourceCategoryName || "danh mục hiện tại"}"?`
                  : `Tất cả ${pageKeys.length.toLocaleString("vi-VN")} ${noun} đã có sẵn trong "${targetName}". Gỡ khỏi "${sourceCategoryName || "danh mục hiện tại"}" để chuyển sang "${targetName}"?`
                : `${inTarget.length.toLocaleString("vi-VN")} ${noun} đã có sẵn trong "${targetName}" sẽ được bỏ qua. Lưu ${rest.toLocaleString("vi-VN")} ${noun} còn lại?`,
              confirmText: isMove ? "Chuyển danh mục" : `Lưu ${rest.toLocaleString("vi-VN")} ${noun}`,
              cancelText: "Quay lại",
            });
            if (!ok) return;
          }
        }
        await doSave(target, false);
      } catch (err) {
        console.error(err);
        toast.error(
          err?.message || (isMove ? `Lỗi khi chuyển danh mục ${noun}!` : `Lỗi khi lưu danh sách ${noun}!`),
          { key: "m11-save-list" },
        );
      }
    })();
  };

  async function doSave(target, exclusive) {
    const res = isFollower
      ? await saveFollowersToList({ ...target, followerIds: pageKeys, exclusive })
      : await savePagesToList({ ...target, pageKeys, exclusive });
    toast.success(
      res?.message || (isMove ? `Đã chuyển ${noun} sang danh mục mới.` : `Đã lưu ${noun} vào danh mục.`),
      { key: "m11-save-list" },
    );
    onSaved?.(res);
    setConflict(null);
    onClose();
  }

  if (!isOpen || !mounted) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4 animate-in fade-in duration-150"
      onClick={(e) => {
        if (e.target === e.currentTarget && !saving) onClose();
      }}
    >
      <div className="relative w-full max-w-xl rounded-2xl bg-white shadow-2xl border border-slate-100 p-6 flex flex-col gap-4 animate-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="flex items-center justify-between pb-1">
          <div className="flex items-center gap-3">
            <div className="size-10 rounded-xl bg-slate-100 flex items-center justify-center text-slate-700">
              <Folder className="size-5 fill-slate-700" />
            </div>
            <div className="flex flex-col">
              <h3 className="text-base font-bold text-[#0F172A]">
                {isMove ? `Chuyển danh mục ${nounTitle}` : isFollower ? "Lưu follower vào danh mục" : "Lưu vào danh sách page chung"}
              </h3>
              <span className="text-[11px] text-slate-500">
                {isMove ? (
                  <>
                    Chuyển <b className="font-semibold text-slate-800">{pageKeys.length.toLocaleString("vi-VN")}</b> {noun}
                    {sourceCategoryName ? (
                      <>
                        {" "}
                        từ <b className="font-semibold text-slate-800">"{sourceCategoryName}"</b>
                      </>
                    ) : null}{" "}
                    sang danh mục khác
                  </>
                ) : (
                  <>
                    Sẽ lưu <b className="font-semibold text-slate-800">{pageKeys.length.toLocaleString("vi-VN")}</b> {noun}
                  </>
                )}
              </span>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="size-8 rounded-lg flex items-center justify-center text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition-colors disabled:opacity-50"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Search Input */}
        <div className="relative w-full">
          <Search className="size-4 absolute left-3.5 top-3.5 text-[#94A3B8]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={`Tìm kiếm danh mục ${noun}...`}
            className="w-full h-11 pl-10 pr-4 rounded-xl border border-slate-300 bg-white text-xs text-[#0F172A] placeholder:text-slate-400 focus:outline-none focus:border-[#2563EB] transition-colors"
          />
        </div>

        {/* Danh mục có sẵn */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-700">
              DANH MỤC CÓ SẴN ({filteredCategories.length})
            </span>
            <span className="text-xs text-slate-400">Click vào danh mục để gán</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 max-h-[220px] overflow-y-auto pr-1">
            {loadingCats && !categories.length ? (
              <div className="col-span-2 py-8 flex items-center justify-center gap-2 text-xs text-slate-500">
                <Loader2 className="size-4 animate-spin text-blue-600" />
                <span>Đang tải danh mục...</span>
              </div>
            ) : filteredCategories.length === 0 ? (
              <div className="col-span-2 py-6 text-center text-xs text-slate-400">
                {selectableCategories.length
                  ? "Không tìm thấy danh mục nào phù hợp"
                  : isMove
                    ? "Chưa có danh mục đích khác — tạo danh mục mới bên dưới"
                    : "Chưa có danh mục — tạo danh mục mới bên dưới"}
              </div>
            ) : (
              filteredCategories.map((cat) => {
                const isSelected = selectedId === cat.id && !typedName;
                const dup = dupByCat[cat.id] || 0;
                const full = isFull(cat.id);
                return (
                  <div
                    key={cat.id}
                    onClick={() => {
                      if (full) {
                        toast.warning(`Tất cả ${noun} đã chọn đã có trong "${cat.name}".`, { key: "m11-save-list" });
                        return;
                      }
                      setSelectedId(cat.id);
                      setNewCatName("");
                    }}
                    title={full ? `Đã có đủ ${pageKeys.length} ${noun} trong danh mục này` : undefined}
                    className={`p-3.5 rounded-xl border transition-all flex items-start gap-3 ${
                      full
                        ? "cursor-not-allowed border-slate-200 bg-slate-50 opacity-60"
                        : isSelected
                          ? "cursor-pointer border-[#2563EB] bg-[#EFF6FF]/60 shadow-xs"
                          : "cursor-pointer border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    {/* Custom Radio Button */}
                    <div className="pt-0.5 shrink-0">
                      <div
                        className={`size-4 rounded-full flex items-center justify-center transition-colors ${
                          isSelected ? "border-2 border-[#2563EB] bg-[#2563EB]" : "border border-slate-300 bg-white"
                        }`}
                      >
                        {isSelected && <div className="size-1.5 rounded-full bg-white" />}
                      </div>
                    </div>

                    <div className="flex flex-col min-w-0 pr-1">
                      <span className="flex items-center gap-1.5 text-xs font-bold text-[#0F172A] leading-tight">
                        <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: pageListColor(cat) }} />
                        <span className="truncate">{cat.name}</span>
                      </span>
                      <span className="text-[11px] text-slate-500 mt-1">
                        Hiện có:{" "}
                        <b className="font-bold text-slate-800">{(cat.item_count ?? cat.page_count ?? 0).toLocaleString("vi-VN")}</b> {noun}
                      </span>
                      {dup > 0 && (
                        <span className="mt-1 inline-flex w-fit items-center rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700">
                          {full ? `Đã có đủ ${dup}/${pageKeys.length}` : `Đã có ${dup}/${pageKeys.length} ${noun} đang chọn`}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Hoặc tạo danh mục mới */}
        <div className="space-y-2 pt-1">
          <button
            type="button"
            onClick={() => {
              if (newInputVisible) setNewCatName("");
              setShowNew(!newInputVisible);
            }}
            aria-expanded={newInputVisible}
            className={`flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider transition-colors ${
              newInputVisible ? "text-[#2563EB]" : "text-slate-700 hover:text-[#2563EB]"
            }`}
          >
            <PlusCircle className="size-3.5" />
            <span>HOẶC TẠO DANH MỤC MỚI</span>
          </button>

          {newInputVisible && (
          <div className="relative">
            <input
              type="text"
              autoFocus
              value={newCatName}
              maxLength={255}
              onChange={(e) => setNewCatName(e.target.value)}
              placeholder={isFollower ? "Nhập tên danh mục mới... (VD: Khách nữ Hà Nội)" : "Nhập tên danh mục mới... (VD: Page Mỹ Phẩm Hà Nội 2026)"}
              className="w-full h-10 px-3.5 pr-10 rounded-xl border border-slate-300 bg-white text-xs text-[#0F172A] placeholder:text-slate-400 focus:outline-none focus:border-[#2563EB] transition-colors"
              onKeyDown={(e) => e.key === "Enter" && canSave && guardSave(handleConfirmSave)}
            />
            <Palette className="size-4 absolute right-3.5 top-3 pointer-events-none" style={{ color: newColor }} />
          </div>
          )}
          {newInputVisible && (
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <span className="text-[11px] text-slate-500">Màu:</span>
              {CATEGORY_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  aria-label={`Màu ${c}`}
                  aria-pressed={c === newColor}
                  onClick={() => setNewColor(c)}
                  className={`size-5 rounded-full ring-offset-2 transition ${c === newColor ? "ring-2 ring-slate-900" : "hover:scale-110"}`}
                  style={{ backgroundColor: c }}
                />
              ))}
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-3 pt-3 border-t border-slate-100">
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="h-10 px-5 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-600 hover:bg-slate-50 transition-colors disabled:opacity-50"
          >
            Hủy bỏ
          </button>
          <button
            type="button"
            onClick={() => guardSave(handleConfirmSave)}
            disabled={!canSave}
            aria-busy={savingApi}
            className="h-10 px-5 rounded-xl bg-[#2563EB] hover:bg-blue-700 text-xs font-bold text-white shadow-sm flex items-center gap-2 transition-colors disabled:opacity-50"
          >
            {savingApi ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
            <span>{isMove ? "Chuyển danh mục" : "Xác nhận lưu"}</span>
          </button>
        </div>
      </div>
      {conflict && (
        <MoveConflictModal
          noun={noun}
          conflict={conflict.info}
          target={conflict.targetName}
          count={pageKeys.length}
          onConfirm={(exclusive) => doSave(conflict.target, exclusive)}
          onClose={() => setConflict(null)}
        />
      )}
    </div>,
    document.body,
  );
}
