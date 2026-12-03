"use client";

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  Download,
  ExternalLink,
  Upload,
  RefreshCw,
  Copy,
  Plus,
  Layers,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { toast } from "@/lib/toast";
import { useActionLock } from "../shared/useActionLock";
import ExportFileModal from "../shared/ExportFileModal";
import { runDelete } from "../_shared";
import useDragRowSelect from "../shared/useDragRowSelect";
import { initialsOf } from "@/modules/module_07_group_spam/shared/components";
import { AVATAR_COLORS } from "@/modules/module_07_group_spam/shared/constants";
import {
  getPageFollowers,
  getScannedPages,
  getPagesWithFollowers,
  importFollowers,
  deletePageFollowers,
  getFollowerListsWithCount,
  createFollowerList,
  deleteFollowerList,
  updateFollowerList,
  saveFollowersToList,
  FOLLOWER_LISTS_EVENT,
} from "../service";
import SavePageListModal from "../shared/SavePageListModal";
import { askConfirm } from "../shared/askConfirm";
import { pageListColor } from "../shared/pageListColor";
import { CategoryMenuButton } from "../shared/CategoryMenu";
import CreateCategoryModal, { CATEGORY_COLORS } from "@/modules/module_10_group_scan/member-list/_components/CreateCategoryModal";
import {
  ListPageHeader,
  ListSidePanel,
  SideNavItem,
  SideSection,
  SideDivider,
  SelectionBar,
  ListPagination,
  TableLoading,
  TableEmpty,
  MasterDetail,
  Checkbox,
} from "../_listLayout";

const ALL_ID = "__all__";
const NO_LIST_ID = "__nolist__";
const LIST_PREFIX = "__list__:"; // mục sidebar là danh mục follower đã lưu
const SIDE_PREVIEW = 5; // số page hiện trước khi bấm "Xem thêm"
const isListId = (id) => String(id).startsWith(LIST_PREFIX);

export default function PageScannerListFollowers() {
  // Khoá nút xuất file / sao chép trong lúc xử lý (bấm liên tục chỉ chạy / báo 1 lần)
  const [isCopyingUid, guardCopyUid] = useActionLock();
  const [pages, setPages] = useState([]);
  const [sideSearch, setSideSearch] = useState("");
  const [activePageKey, setActivePageKey] = useState(ALL_ID);

  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(true);
  const [selectedIds, setSelectedIds] = useState([]);

  /* Danh mục follower đã lưu (DB) + số follower chưa có danh mục */
  const [lists, setLists] = useState([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [newListName, setNewListName] = useState("");
  const [newListColor, setNewListColor] = useState(CATEGORY_COLORS[0]);
  const [creating, setCreating] = useState(false);
  const [moveIds, setMoveIds] = useState(null); // != null → mở modal chuyển / lưu danh mục

  const loadLists = useCallback(async () => {
    try {
      const res = await getFollowerListsWithCount();
      setLists(res.items);
    } catch (err) {
      console.error("[PageScanner] tải danh mục follower lỗi:", err);
    }
  }, []);

  useEffect(() => {
    loadLists();
    window.addEventListener(FOLLOWER_LISTS_EVENT, loadLists);
    return () => window.removeEventListener(FOLLOWER_LISTS_EVENT, loadLists);
  }, [loadLists]);

  const loadPages = useCallback(() => {
    return (async () => {
      try {
        const byFl = await getPagesWithFollowers().catch(() => null);
        if (byFl?.items?.length) {
          setPages(byFl.items);
          return;
        }
        const data = await getScannedPages({
          page: 1,
          page_size: 200,
          sort_by: "followers",
          sort_dir: "desc",
        });
        setPages(data.items || []);
      } catch {
        setPages([]);
      }
    })();
  }, []);

  useEffect(() => {
    loadPages();
  }, [loadPages]);

  const filteredPages = useMemo(() => {
    const q = sideSearch.trim().toLowerCase();
    if (!q) return pages;
    return pages.filter(
      (p) =>
        `${p.page_name || ""}`.toLowerCase().includes(q) ||
        `${p.page_key || ""}`.toLowerCase().includes(q),
    );
  }, [pages, sideSearch]);

  const filteredLists = useMemo(() => {
    const q = sideSearch.trim().toLowerCase();
    if (!q) return lists;
    return lists.filter((l) => `${l.name || ""}`.toLowerCase().includes(q));
  }, [lists, sideSearch]);

  /* Cột trái: nhóm thu gọn được (nhớ theo máy) + "Xem thêm" khi nhiều page */
  const [sideOpen, setSideOpen] = useState({ lists: true, pages: true });
  useEffect(() => {
    // Đọc sau khi mount (tránh lệch HTML khi render phía server)
    try {
      const saved = JSON.parse(localStorage.getItem("m11.listFollowers.sideOpen") || "{}");
      if (saved && typeof saved === "object") setSideOpen((prev) => ({ ...prev, ...saved }));
    } catch {
      /* bỏ qua */
    }
  }, []);
  const toggleSide = (k) =>
    setSideOpen((prev) => {
      const next = { ...prev, [k]: !prev[k] };
      try {
        localStorage.setItem("m11.listFollowers.sideOpen", JSON.stringify(next));
      } catch {
        /* bỏ qua */
      }
      return next;
    });
  const [showAllPages, setShowAllPages] = useState(false);
  const shownPages = useMemo(() => {
    if (sideSearch || showAllPages || filteredPages.length <= SIDE_PREVIEW) return filteredPages;
    const head = filteredPages.slice(0, SIDE_PREVIEW);
    // Page đang chọn nằm ngoài 5 mục đầu vẫn được hiện
    const act = filteredPages.find((p) => p.page_key === activePageKey);
    return act && !head.includes(act) ? [...head, act] : head;
  }, [filteredPages, sideSearch, showAllPages, activePageKey]);
  const hiddenPageCount = filteredPages.length - shownPages.length;
  const allUidCount = useMemo(
    () => pages.reduce((sum, p) => sum + (Number(p.scanned_uid_count) || 0), 0),
    [pages],
  );

  const activeList = useMemo(
    () =>
      isListId(activePageKey)
        ? lists.find((l) => `${LIST_PREFIX}${l.id}` === activePageKey) || null
        : null,
    [lists, activePageKey],
  );
  const activePage = useMemo(
    () =>
      activePageKey === ALL_ID || activePageKey === NO_LIST_ID || isListId(activePageKey)
        ? null
        : pages.find((p) => p.page_key === activePageKey),
    [pages, activePageKey],
  );

  const load = useCallback(
    (p = 1) => {
      const id = activePageKey;
      const inList = isListId(id);
      return getPageFollowers({
        page: p,
        page_size: pageSize,
        keyword: keyword.trim() || undefined,
        page_key: id !== ALL_ID && id !== NO_LIST_ID && !inList ? id : undefined,
        list_id: inList ? id.slice(LIST_PREFIX.length) : undefined,
        no_list: id === NO_LIST_ID ? true : undefined,
      })
        .then((data) => {
          const rows = data.items || [];
          const tot = Number(data.total) || 0;
          if (p > 1 && rows.length === 0 && tot > 0) {
            const lastPage = Math.max(1, Math.ceil(tot / pageSize));
            if (lastPage < p) return load(lastPage);
          }
          setItems(rows);
          setTotal(tot);
          setPage(p);
          setSelectedIds([]);
        })
        .catch((err) => {
          toast.error(`Lỗi tải DS followers: ${err.message}`);
        })
        .finally(() => setLoading(false));
    },
    [pageSize, keyword, activePageKey],
  );

  useEffect(() => {
    load(1);
  }, [activePageKey, pageSize]); // eslint-disable-line react-hooks/exhaustive-deps

  const reload = (p = 1) => {
    setLoading(true);
    return load(p);
  };

  /* Chiều cao phần đầu dính (đổi khi hiện thanh "đang tick chọn") → vị trí dính của tiêu đề cột */
  const stickyHeadRef = useRef(null);
  const [stickyHeadHeight, setStickyHeadHeight] = useState(0);
  useLayoutEffect(() => {
    const el = stickyHeadRef.current;
    if (!el) return undefined;
    const measure = () => setStickyHeadHeight(el.offsetHeight);
    measure();
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  /* Chỉ phủ khe 24px phía trên khi phần đầu đang dính — lúc chưa cuộn, dải phủ sẽ che dòng mô tả trang */
  const [headStuck, setHeadStuck] = useState(false);
  useEffect(() => {
    const el = stickyHeadRef.current;
    const scroller = el?.closest("main");
    if (!el || !scroller) return undefined;
    const check = () => {
      const padTop = parseFloat(getComputedStyle(scroller).paddingTop) || 0;
      const offset = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      setHeadStuck(scroller.scrollTop > 0 && offset <= padTop + 1);
    };
    check();
    scroller.addEventListener("scroll", check, { passive: true });
    window.addEventListener("resize", check);
    return () => {
      scroller.removeEventListener("scroll", check);
      window.removeEventListener("resize", check);
    };
  }, []);

  const selectPage = (key) => {
    if (key === activePageKey) return;
    setLoading(true);
    setActivePageKey(key);
  };

  const rowId = (r) => String(r.id || `${r.page_key}-${r.follower_key}`);

  /* Toàn bộ follower của danh sách đang xem (mọi trang, cùng bộ lọc) — tải theo lô 1000 */
  const loadAllFollowers = async () => {
    const id = activePageKey;
    const inList = isListId(id);
    const base = {
      page_size: 1000,
      keyword: keyword.trim() || undefined,
      page_key: id !== ALL_ID && id !== NO_LIST_ID && !inList ? id : undefined,
      list_id: inList ? id.slice(LIST_PREFIX.length) : undefined,
      no_list: id === NO_LIST_ID ? true : undefined,
    };
    const out = [];
    for (let p = 1; p <= 50; p += 1) {
      const data = await getPageFollowers({ ...base, page: p });
      const chunk = data.items || [];
      out.push(...chunk);
      if (chunk.length < 1000 || out.length >= (Number(data.total) || 0)) break;
    }
    return out;
  };

  /* Xuất file: hộp thoại chọn Excel / CSV / TXT + phạm vi */
  const [exportScope, setExportScope] = useState(null); // != null → mở hộp thoại, giá trị = phạm vi mặc định
  const handleExport = () => setExportScope(selectedIds.length ? "selected" : "view");
  /* Toàn bộ followers trong kho (mọi page, không theo cột trái / tìm kiếm) — tải theo lô 1000 */
  const loadAllStoreFollowers = async () => {
    const out = [];
    for (let p = 1; p <= 200; p += 1) {
      const data = await getPageFollowers({ page: p, page_size: 1000 });
      const chunk = data.items || [];
      out.push(...chunk);
      if (chunk.length < 1000 || out.length >= (Number(data.total) || 0)) break;
    }
    return out;
  };
  const uidOf = (r) => String(r.follower_key || r.user_uid || "").replace(/^id:|^user:/, "");
  const buildExportScopes = (detailTitle) => [
    {
      id: "selected",
      label: "Các follower đã chọn",
      count: selectedIds.length,
      fileName: "followers_da_chon",
      getRows: () => items.filter((r) => selectedIds.includes(rowId(r))),
    },
    {
      id: "view",
      label: `Danh sách đang xem "${detailTitle}" (mọi trang)`,
      count: total,
      fileName: `followers_${detailTitle}`,
      getRows: loadAllFollowers,
    },
    {
      id: "all",
      label: "Toàn bộ followers trong kho (mọi page)",
      count: allUidCount || null,
      fileName: "followers_toan_bo",
      getRows: loadAllStoreFollowers,
    },
  ];
  const followerTable = (rows) => ({
    headers: ["STT", "Họ và Tên", "UID Facebook", "Profile Link", "Avatar", "Page nguồn"],
    rows: rows.map((r, i) => {
      const uid = uidOf(r);
      return [
        i + 1,
        r.follower_name || r.user_name || "",
        uid,
        r.profile_url || (uid ? `https://facebook.com/${uid}` : ""),
        r.avatar_url || "",
        r.page_name || r.page_key || "",
      ];
    }),
    widths: [6, 28, 20, 42, 40, 28],
  });

  const handleDeleteSelected = async () => {
    const numericIds = items
      .filter((r) => selectedIds.includes(rowId(r)) && r.id != null)
      .map((r) => r.id);
    const n = await runDelete({
      count: numericIds.length,
      noun: "followers",
      request: () => deletePageFollowers({ follower_ids: numericIds }),
    });
    if (n == null) return;
    setSelectedIds([]);
    loadLists(); // xoá follower → tự gỡ khỏi danh mục, cập nhật số đếm
    loadPages(); // cập nhật số đếm "Tất cả followers" & "Page đã quét"
    reload(page);
  };

  const selectedNumericIds = () =>
    items.filter((r) => selectedIds.includes(rowId(r)) && r.id != null).map((r) => Number(r.id));

  const [editList, setEditList] = useState(null); // != null → modal đang sửa danh mục này

  const openEditList = (l) => {
    setEditList(l);
    setNewListName(l.name || "");
    setNewListColor(pageListColor(l));
    setCreateOpen(true);
  };

  const openCreateList = () => {
    setEditList(null);
    setNewListName("");
    setNewListColor(CATEGORY_COLORS[lists.length % CATEGORY_COLORS.length]);
    setCreateOpen(true);
  };

  /* Tạo danh mục; đang tick follower thì lưu luôn các follower đó vào danh mục mới */
  const handleCreateList = async (e) => {
    e.preventDefault();
    const name = newListName.trim();
    if (creating) return;
    if (!name) {
      toast.error("Vui lòng nhập tên danh mục.");
      return;
    }
    setCreating(true);
    if (editList) {
      try {
        await updateFollowerList(editList.id, { name, color: newListColor });
        toast.success(`Đã cập nhật danh mục “${name}”`);
        setCreateOpen(false);
        setEditList(null);
      } catch (err) {
        toast.error(`Lỗi sửa danh mục: ${err.message}`);
      } finally {
        setCreating(false);
      }
      return;
    }
    try {
      const cat = await createFollowerList(name, newListColor);
      const ids = selectedNumericIds();
      if (ids.length) await saveFollowersToList({ categoryId: cat.id, followerIds: ids });
      selectPage(`${LIST_PREFIX}${cat.id}`);
      toast.success(cat.created ? `Đã tạo danh mục “${cat.name}”` : `Danh mục “${cat.name}” đã có — đã mở danh mục này.`);
      setCreateOpen(false);
    } catch (err) {
      toast.error(`Lỗi tạo danh mục: ${err.message}`);
    } finally {
      setCreating(false);
    }
  };

  const handleMoveToList = () => {
    const ids = selectedNumericIds();
    if (ids.length) setMoveIds(ids);
  };

  const handleMoved = () => {
    setSelectedIds([]);
    if (activeList || activePageKey === NO_LIST_ID) reload(page);
  };

  /* Xóa page (menu ⋮ trên page đã quét): xoá toàn bộ followers đã quét của page — page vẫn còn trong Danh sách page */
  const deletePage = async (p) => {
    const name = p.page_name || p.page_key;
    const count = Number(p.scanned_uid_count ?? 0) || 0;
    const ok = await askConfirm({
      title: "Xóa page và followers liên quan",
      description: (
        <>
          Xóa page <b>&quot;{name}&quot;</b> cùng <b>{count.toLocaleString("vi-VN")} follower</b> đã quét của page này khỏi
          danh sách followers?
          <br />
          Follower cũng bị gỡ khỏi các danh mục đã lưu. Page vẫn còn trong Danh sách page. Không thể hoàn tác.
        </>
      ),
      confirmText: "Xóa page và followers",
    });
    if (!ok) return;
    try {
      const res = await deletePageFollowers({ page_key: p.page_key });
      setSelectedIds([]);
      await loadPages();
      loadLists();
      if (activePageKey === p.page_key) selectPage(ALL_ID);
      else reload(page);
      toast.success(
        `Đã xóa page "${name}" và ${Number(res?.deleted || 0).toLocaleString("vi-VN")} follower liên quan.`,
        { key: "m11-delete-follower-page" },
      );
    } catch (err) {
      toast.error(`Lỗi xóa page: ${err?.message || "Không xóa được."}`);
    }
  };

  /* Xóa một danh mục follower (menu ⋮ trên thẻ danh mục) */
  const deleteList = async (l) => {
    const ok = await askConfirm({
      title: "Xóa danh mục",
      description: `Xóa danh mục "${l.name}"? Các follower trong kho vẫn giữ nguyên.`,
      confirmText: "Xóa danh mục",
    });
    if (!ok) return;
    try {
      await deleteFollowerList(l.id);
      if (activePageKey === `${LIST_PREFIX}${l.id}`) selectPage(ALL_ID);
      toast.success(`Đã xóa danh mục "${l.name}".`);
    } catch (err) {
      toast.error(`Lỗi xóa danh mục: ${err.message}`);
    }
  };

  const handleImportFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    try {
      const text = await file.text();
      const lines = text
        .split(/\r?\n/)
        .map((l) => l.trim())
        .filter(Boolean);
      if (!lines.length) {
        toast.warning("File trống.");
        return;
      }
      const start = /page_key|follower/i.test(lines[0]) ? 1 : 0;
      const itemsIn = [];
      for (let i = start; i < lines.length; i++) {
        const cols = lines[i]
          .split(",")
          .map((c) => c.replace(/^"|"$/g, "").trim());
        const [pk, fk, name, url, gender, location] = cols;
        if (!pk || !fk) continue;
        itemsIn.push({
          page_key: pk,
          follower_key: fk,
          follower_name: name || null,
          profile_url: url || null,
          gender: gender || null,
          location: location || null,
        });
      }
      if (!itemsIn.length) {
        toast.warning(
          "Không parse được dòng hợp lệ (cần page_key, follower_key).",
        );
        return;
      }
      const res = await importFollowers({ items: itemsIn });
      toast.success(`Import: +${res.inserted} mới · ${res.updated} cập nhật`);
      reload(1);
    } catch (err) {
      toast.error(err.message || "Lỗi import");
    }
  };

  const allSelected = items.length > 0 && selectedIds.length === items.length;

  /* Kéo chuột trên bảng để chọn nhiều follower (Ctrl giữ lựa chọn cũ, Shift + click chọn dải) */
  const drag = useDragRowSelect({
    ids: items.map(rowId),
    isSelected: (k) => selectedIds.includes(k),
    onSet: setSelectedIds,
    onToggle: (k) => setSelectedIds((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k])),
  });
  const detailTitle =
    activeList?.name ||
    (activePageKey === NO_LIST_ID ? "Chưa có danh mục" : null) ||
    activePage?.page_name ||
    "Tất cả followers";
  const titleDot = activeList ? pageListColor(activeList) : activePageKey === NO_LIST_ID ? "#CBD5E1" : "#10B981";

  return (
    <div className="pb-8">
      <ListPageHeader
        title="Danh sách followers quét"
        subtitle="Cơ sở dữ liệu người theo dõi (Followers), khách hàng tiềm năng đã thu thập được phân loại theo từng Fanpage."
        actionHref="/scanner/followers"
        actionLabel="Quét followers"
        actions={
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-8 gap-1.5 border-slate-300 bg-white text-[11px] font-semibold text-slate-800 hover:bg-slate-50"
            onClick={() => setExportScope("all")}
          >
            <Download className="size-3.5 text-emerald-600" /> Xuất toàn bộ file
          </Button>
        }
      />

      <MasterDetail
        side={
          <ListSidePanel
            title="Danh mục"
            search={sideSearch}
            onSearchChange={setSideSearch}
            searchPlaceholder="Tìm page / danh mục…"
            // Cuộn trang vẫn giữ cột danh mục trong tầm nhìn (main của AppShell là vùng cuộn, p-6)
            className="lg:sticky lg:top-0"
            headerRight={
              <Button type="button" size="sm" className="h-7 gap-1 text-[10px]" onClick={openCreateList}>
                <Plus className="size-3" /> Thêm
              </Button>
            }
          >
            {/* Bộ lọc hệ thống */}
            <SideNavItem
              active={activePageKey === ALL_ID}
              onClick={() => selectPage(ALL_ID)}
              title="Tất cả followers"
              tooltip="Toàn bộ followers đã quét"
              icon={<Layers className="size-3.5 text-slate-500" />}
              badge={allUidCount > 0 ? allUidCount.toLocaleString("vi-VN") : undefined}
            />

            <SideDivider />
            <SideSection
              title="Danh mục đã lưu"
              count={lists.length}
              open={sideOpen.lists || Boolean(sideSearch)}
              onToggle={() => toggleSide("lists")}
            >
              {filteredLists.map((l) => (
                <SideNavItem
                  key={`list-${l.id}`}
                  active={activePageKey === `${LIST_PREFIX}${l.id}`}
                  onClick={() => selectPage(`${LIST_PREFIX}${l.id}`)}
                  title={l.name}
                  tooltip={`${l.name} · ${(l.item_count || 0).toLocaleString("vi-VN")} follower`}
                  icon={<span className="size-2.5 rounded-full" style={{ backgroundColor: pageListColor(l) }} />}
                  badge={(l.item_count || 0).toLocaleString("vi-VN")}
                  menu={() => (
                    <CategoryMenuButton
                      label={`Tùy chọn ${l.name}`}
                      onEdit={() => openEditList(l)}
                      onDelete={() => deleteList(l)}
                    />
                  )}
                />
              ))}
              {!lists.length && !sideSearch ? (
                <p className="px-2.5 py-1.5 text-[11px] text-slate-400">Chưa có danh mục — bấm “Thêm” để tạo.</p>
              ) : null}
            </SideSection>

            <SideDivider />
            <SideSection
              title="Page đã quét"
              count={pages.length}
              open={sideOpen.pages || Boolean(sideSearch)}
              onToggle={() => toggleSide("pages")}
            >
              {shownPages.map((p, i) => {
                const uidCount = p.scanned_uid_count ?? p.follower_uid_count ?? p.follower_count;
                const pid = String(p.page_key || "").replace(/^id:|^user:/, "");
                return (
                  <SideNavItem
                    key={p.page_key}
                    active={activePageKey === p.page_key}
                    onClick={() => selectPage(p.page_key)}
                    title={
                      p.in_store === false ? (
                        <span className="flex min-w-0 items-center gap-1.5">
                          <span className="truncate text-slate-500">{p.page_name || p.page_key}</span>
                          <span className="shrink-0 rounded border border-slate-200 bg-slate-50 px-1 text-[9px] font-semibold uppercase tracking-wide text-slate-400">
                            Đã xoá
                          </span>
                        </span>
                      ) : (
                        p.page_name || p.page_key
                      )
                    }
                    tooltip={`${p.page_name || p.page_key} · ID: ${pid}${
                      p.in_store === false ? " · đã xoá khỏi DS page (followers vẫn giữ)" : ""
                    }`}
                    icon={
                      <Avatar className="size-5 border border-slate-200">
                        {p.avatar_url && <AvatarImage src={p.avatar_url} />}
                        <AvatarFallback className={`text-[8px] ${AVATAR_COLORS[i % AVATAR_COLORS.length]}`}>
                          {initialsOf(p.page_name || "FB")}
                        </AvatarFallback>
                      </Avatar>
                    }
                    badge={uidCount != null ? Number(uidCount).toLocaleString("vi-VN") : undefined}
                    menu={() => (
                      <CategoryMenuButton
                        label={`Tùy chọn ${p.page_name || p.page_key}`}
                        deleteLabel="Xóa page"
                        onDelete={() => deletePage(p)}
                      />
                    )}
                  />
                );
              })}
              {hiddenPageCount > 0 ? (
                <button
                  type="button"
                  onClick={() => setShowAllPages(true)}
                  className="w-full rounded-md px-2.5 py-1.5 text-left text-[11px] font-semibold text-primary hover:bg-slate-50"
                >
                  Xem thêm {hiddenPageCount.toLocaleString("vi-VN")} page
                </button>
              ) : null}
              {showAllPages && !sideSearch && filteredPages.length > SIDE_PREVIEW ? (
                <button
                  type="button"
                  onClick={() => setShowAllPages(false)}
                  className="w-full rounded-md px-2.5 py-1.5 text-left text-[11px] font-semibold text-slate-500 hover:bg-slate-50"
                >
                  Thu gọn
                </button>
              ) : null}
              {!pages.length && !sideSearch ? (
                <p className="px-2.5 py-1.5 text-[11px] text-slate-400">Chưa có page — chạy Quét followers trước.</p>
              ) : null}
            </SideSection>

            {!filteredPages.length && !filteredLists.length && sideSearch ? (
              <p className="px-2 py-6 text-center text-[11px] text-slate-400">Không khớp page / danh mục.</p>
            ) : null}
          </ListSidePanel>
        }
      >
        {/* Không overflow-hidden: sẽ chặn sticky của phần đầu bảng */}
        <Card className="border-slate-200 shadow-sm">
          {/* Phần đầu (tiêu đề, nút, tìm kiếm, thanh chọn) dính trên cùng khi cuộn trang */}
          {/* top-0: thẳng hàng với cột Danh mục Page. main (vùng cuộn) có p-6 nên phía trên còn khe 24px —
              dải ::before màu nền phủ khe đó để dòng bảng cuộn qua không lộ ra */}
          <div
            ref={stickyHeadRef}
            className={`sticky top-0 z-30 rounded-t-xl bg-white ${
              headStuck
                ? "before:pointer-events-none before:absolute before:-inset-x-px before:-top-6 before:h-6 before:bg-background before:content-['']"
                : ""
            }`}
          >
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="size-2.5 rounded-full" style={{ backgroundColor: titleDot }} />
                <h2 className="font-heading text-sm font-bold text-slate-800">
                  {detailTitle}
                </h2>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-400">
                Tổng tệp quét:{" "}
                <strong className="text-slate-700">
                  {total.toLocaleString("vi-VN")} UID
                </strong>{" "}
                • Cập nhật lần cuối: hôm nay
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-[11px]"
                onClick={() => reload(1)}
              >
                <RefreshCw className="size-3.5" /> Làm mới
              </Button>
              <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 text-[11px] font-medium hover:bg-slate-50">
                <Upload className="size-3.5" /> Nhập file
                <input
                  type="file"
                  accept=".csv,.txt"
                  className="hidden"
                  onChange={handleImportFile}
                />
              </label>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 border-emerald-600 bg-emerald-600 text-[11px] text-white hover:bg-emerald-700 hover:text-white"
                onClick={handleExport}
              >
                <Download className="size-3.5" /> Xuất file
              </Button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 px-5 py-3">
            <div className="relative min-w-[220px] flex-1">
              <Input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && reload(1)}
                placeholder="Tìm kiếm theo UID, Tên người dùng…"
                className="h-9 text-[11px]"
              />
            </div>
          </div>

          <div className="px-5">
            <SelectionBar
              count={selectedIds.length}
              onExport={handleExport}
              onMoveCategory={handleMoveToList}
              moveLabel={activeList ? "Chuyển danh mục" : "Lưu vào danh mục"}
              onDelete={handleDeleteSelected}
            />
          </div>
          </div>

          {/* Màn rộng: bỏ overflow để tiêu đề cột dính theo trang, ngay dưới phần đầu; màn hẹp: cuộn ngang */}
          <div ref={drag.setContainer} className="overflow-x-auto lg:overflow-visible">
            <table className="w-full min-w-[720px] text-left text-[11px]">
              <thead
                className="z-20 bg-slate-50 text-slate-500 lg:sticky lg:top-[var(--m11-head-h)]"
                style={{ "--m11-head-h": `${stickyHeadHeight}px` }}
              >
                <tr className="border-b border-slate-200">
                  <th className="w-10 px-4 py-3">
                    <Checkbox
                      checked={allSelected}
                      onCheckedChange={(c) =>
                        setSelectedIds(c ? items.map(rowId) : [])
                      }
                    />
                  </th>
                  <th className="w-12 px-3 py-3 font-semibold">STT</th>
                  <th className="px-3 py-3 font-semibold">HỌ VÀ TÊN</th>
                  <th className="px-3 py-3 font-semibold">UID FACEBOOK</th>
                  <th className="px-3 py-3 font-semibold">PROFILE LINK</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <TableLoading colSpan={5} />
                ) : items.length === 0 ? (
                  <TableEmpty
                    colSpan={5}
                    message="Chưa có followers — import CSV hoặc chạy Quét followers."
                  />
                ) : (
                  items.map((r, idx) => {
                    const id = rowId(r);
                    const selected = selectedIds.includes(id);
                    const rawUid = String(
                      r.follower_key || r.user_uid || r.id || "",
                    ).replace(/^id:|^user:/, "");
                    const fullName =
                      r.follower_name || r.user_name || "Người dùng Facebook";
                    const profileUrl =
                      r.profile_url ||
                      (rawUid ? `https://www.facebook.com/${rawUid}` : "");
                    const shortLink = profileUrl
                      ? profileUrl
                          .replace(
                            /^https?:\/\/(m\.|www\.|mbasic\.)?facebook\.com\//,
                            "fb.com/",
                          )
                          .slice(0, 28)
                      : "—";
                    return (
                      <tr
                        key={id}
                        {...drag.rowProps(id)}
                        className={`cursor-pointer ${
                          selected ? "bg-blue-50/50" : "hover:bg-slate-50"
                        }`}
                      >
                        <td className="px-4 py-2.5" data-no-row-selection onClick={(e) => e.stopPropagation()}>
                          <Checkbox
                            checked={selected}
                            onCheckedChange={(c) =>
                              setSelectedIds((prev) =>
                                c
                                  ? [...prev, id]
                                  : prev.filter((x) => x !== id),
                              )
                            }
                          />
                        </td>
                        <td className="px-3 py-2.5 font-mono text-slate-400">
                          {String((page - 1) * pageSize + idx + 1).padStart(
                            2,
                            "0",
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-2.5">
                            <Avatar className="relative size-7">
                              <AvatarImage
                                src={r.avatar_url}
                                className="absolute inset-0 z-10"
                                onError={(e) => {
                                  e.currentTarget.style.display = "none";
                                }}
                              />
                              <AvatarFallback
                                className={
                                  AVATAR_COLORS[idx % AVATAR_COLORS.length]
                                }
                              >
                                {initialsOf(fullName)}
                              </AvatarFallback>
                            </Avatar>
                            <span className="font-semibold text-slate-800">
                              {fullName}
                            </span>
                          </div>
                        </td>
                        <td className="px-3 py-2.5 font-mono text-slate-600">
                          <div className="inline-flex items-center gap-1.5">
                            <span>{rawUid || "—"}</span>
                            {rawUid && (
                              <button
                                type="button"
                                onClick={() =>
                                  guardCopyUid(async () => {
                                    try {
                                      await navigator.clipboard?.writeText(rawUid);
                                      toast.success(`Đã sao chép UID ${rawUid}`, { key: "m11-list-followers-copy" });
                                    } catch {
                                      toast.error("Không sao chép được UID", { key: "m11-list-followers-copy" });
                                    }
                                  })
                                }
                                disabled={isCopyingUid}
                                className="text-slate-400 hover:text-primary"
                                title="Sao chép UID"
                              >
                                <Copy className="size-3" />
                              </button>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          {profileUrl ? (
                            <a
                              href={profileUrl}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex max-w-[220px] items-center gap-1 truncate font-medium text-primary hover:underline"
                            >
                              {shortLink}
                              <ExternalLink className="size-3 shrink-0" />
                            </a>
                          ) : (
                            "—"
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-5 py-2">
            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              <span>Hàng mỗi trang:</span>
              <select
                value={pageSize}
                onChange={(e) => setPageSize(Number(e.target.value) || 10)}
                className="h-7 rounded border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-700 outline-none"
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
              </select>
            </div>
            <div className="flex-1">
              <ListPagination
                page={page}
                pageSize={pageSize}
                total={total}
                onPageChange={(p) => reload(p)}
              />
            </div>
          </div>
        </Card>
      </MasterDetail>

      <CreateCategoryModal
        open={createOpen}
        onClose={() => {
          if (!creating) setCreateOpen(false);
        }}
        categoryName={newListName}
        onCategoryNameChange={setNewListName}
        onSubmit={handleCreateList}
        color={newListColor}
        onColorChange={setNewListColor}
        title={editList ? "Sửa danh mục Follower" : "Thêm mới danh mục Follower"}
        label="Tên danh mục Follower"
        submitLabel={editList ? "Lưu thay đổi" : "Tạo danh mục"}
        busyLabel={editList ? "Đang lưu…" : "Đang tạo…"}
        placeholder="Ví dụ: Khách nữ Hà Nội..."
        maxLength={255}
        takenNames={lists.filter((l) => l.id !== editList?.id).map((l) => l.name)}
        busy={creating}
      />

      <ExportFileModal
        open={exportScope !== null}
        onClose={() => setExportScope(null)}
        title="Xuất danh sách followers"
        scopes={buildExportScopes(detailTitle)}
        defaultScope={exportScope}
        toTable={followerTable}
        lineOf={uidOf}
        baseName="followers"
        sheetName="Followers"
        noun="follower"
      />

      <SavePageListModal
        kind="follower"
        isOpen={moveIds !== null}
        onClose={() => setMoveIds(null)}
        pageKeys={moveIds || []}
        itemNames={Object.fromEntries(items.map((r) => [Number(r.id), r.follower_name || r.follower_key]))}
        sourceCategoryId={activeList?.id ?? null}
        sourceCategoryName={activeList?.name || ""}
        onSaved={handleMoved}
      />
    </div>
  );
}
