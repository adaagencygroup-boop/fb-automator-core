"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Download,
  ExternalLink,
  BadgeCheck,
  Phone,
  Plus,
  RefreshCw,
  RotateCcw,
  Hash,
  Search,
  Trash2,
  Layers,
  CircleDashed,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { toast } from "@/lib/toast";
import ExportFileModal from "../shared/ExportFileModal";
import { askConfirm } from "../shared/askConfirm";
import useDragRowSelect from "../shared/useDragRowSelect";
import { initialsOf } from "@/modules/module_07_group_spam/shared/components";
import { AVATAR_COLORS } from "@/modules/module_07_group_spam/shared/constants";
import {
  getScannedPages,
  getSearchKeywords,
  createPageList,
  deletePageList,
  updatePageList,
  savePagesToList,
  deleteScannedPages,
  deleteSearchKeyword,
  countAllPages,
  countUnlistedPages,
} from "../service";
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
import { usePageLists } from "../shared/usePageLists";
import SavePageListModal from "../shared/SavePageListModal";
import { pageListColor } from "../shared/pageListColor";
import { CategoryMenuButton } from "../shared/CategoryMenu";
import { runDelete } from "../_shared";
import { matchesInfoFilter, matchesRegion, VN_PROVINCES_34 } from "../utils.mjs";
import CreateCategoryModal, { CATEGORY_COLORS } from "@/modules/module_10_group_scan/member-list/_components/CreateCategoryModal";

const ALL_ID = "__all__";
const KW_PREFIX = "kw:";
const LIST_PREFIX = "list:";
/** Page chưa thuộc danh mục đã lưu nào */
const NO_LIST_ID = "__nolist__";
const KEYWORD_PREVIEW = 5; // số từ khóa hiện trước khi bấm "Xem thêm"

/** Làm sạch category FB (bỏ đoạn " · N followers"). */
function cleanCategory(raw) {
  const s = String(raw || "").trim();
  if (!s) return "";
  return s
    .replace(/\s*[·•]\s*\d[\d.,]*\s*followers?\b/gi, "")
    .replace(/\s*[·•]\s*\d[\d.,]*\s*người theo dõi\b/gi, "")
    .replace(/^(Facebook\s*[·•]\s*)+/i, "")
    .trim();
}

/** Tag hiển thị: matched_hashtags + source_keywords (unique). */
function pageTags(row) {
  const out = [];
  const seen = new Set();
  const push = (v) => {
    const t = String(v || "").trim().replace(/^#/, "");
    if (!t) return;
    const key = t.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push(t.startsWith("#") ? t : t);
  };
  const mh = row?.matched_hashtags;
  if (Array.isArray(mh)) mh.forEach(push);
  else if (typeof mh === "string" && mh.trim()) {
    try {
      const parsed = JSON.parse(mh);
      if (Array.isArray(parsed)) parsed.forEach(push);
      else
        mh.split(/[,;|]/).forEach(push);
    } catch {
      mh.split(/[,;|]/).forEach(push);
    }
  }
  (row?.source_keywords || []).forEach(push);
  return out;
}

export default function PageScannerListPages() {
  // Khoá nút xuất file trong lúc xử lý (bấm liên tục chỉ xuất / báo 1 lần)
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);
  const [keyword, setKeyword] = useState("");
  const [loading, setLoading] = useState(true);
  const [selectedKeys, setSelectedKeys] = useState([]);

  const [keywords, setKeywords] = useState([]);
  const { lists, reload: reloadLists } = usePageLists();
  const [moveKeys, setMoveKeys] = useState(null); // != null → mở modal "Chuyển vào danh mục"
  const [createOpen, setCreateOpen] = useState(false);
  const [newListName, setNewListName] = useState("");
  const [newListColor, setNewListColor] = useState(CATEGORY_COLORS[0]);
  const [unlistedCount, setUnlistedCount] = useState(null);
  const refreshUnlisted = useCallback(() => {
    countUnlistedPages().then(setUnlistedCount).catch(() => {});
  }, []);
  // Đếm lại "Chưa có danh mục" mỗi khi danh mục đổi (tạo / lưu / xóa bắn PAGE_LISTS_EVENT → lists mới)
  useEffect(() => {
    refreshUnlisted();
  }, [lists, refreshUnlisted]);
  const [creating, setCreating] = useState(false);
  const [sideSearch, setSideSearch] = useState("");
  const [activeId, setActiveId] = useState(ALL_ID);
  const [infoFilter, setInfoFilter] = useState("ALL");
  const [regionFilter, setRegionFilter] = useState("ALL");
  const [allPagesTotal, setAllPagesTotal] = useState(null);
  const reqSeqRef = useRef(0);
  const searchTimerRef = useRef(null);
  const mountedRef = useRef(false);
  const skipNextKeywordEffectRef = useRef(false);

  /* Bố cục giống DS followers: cả trang cuộn, phần đầu dính, tiêu đề cột dính ngay dưới phần đầu.
     - headHeight: vị trí dính của tiêu đề cột (đổi khi hiện thanh "đang tick chọn").
     - headStuck: chỉ phủ khe p-6 phía trên khi đang dính — lúc chưa cuộn dải phủ sẽ che tiêu đề trang.
     - tableFits: bảng (min 1280px) vừa khung → bỏ cuộn ngang để tiêu đề cột dính theo trang; không vừa thì giữ
       cuộn ngang (tiêu đề cột không dính được trong khung cuộn ngang, nhưng không mất cột). */
  const stickyHeadRef = useRef(null);
  const tableBoxRef = useRef(null);
  const [headHeight, setHeadHeight] = useState(0);
  const [headStuck, setHeadStuck] = useState(false);
  const [tableFits, setTableFits] = useState(false);
  useEffect(() => {
    const head = stickyHeadRef.current;
    const box = tableBoxRef.current;
    const scroller = head?.closest("main");
    if (!head || !scroller) return undefined;
    const check = () => {
      const padTop = parseFloat(getComputedStyle(scroller).paddingTop) || 0;
      const offset = head.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      setHeadStuck(scroller.scrollTop > 0 && offset <= padTop + 1);
      setHeadHeight(head.offsetHeight);
      const table = box?.querySelector("table");
      if (box && table) setTableFits(table.offsetWidth <= box.clientWidth + 1);
    };
    check();
    scroller.addEventListener("scroll", check, { passive: true });
    window.addEventListener("resize", check);
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(check) : null;
    ro?.observe(head);
    if (box) ro?.observe(box);
    return () => {
      scroller.removeEventListener("scroll", check);
      window.removeEventListener("resize", check);
      ro?.disconnect();
    };
  }, []);

  const loadKeywords = useCallback(() => {
    return getSearchKeywords()
      .then((data) => setKeywords(data.items || []))
      .catch(() => setKeywords([]));
  }, []);

  useEffect(() => {
    loadKeywords();
  }, [loadKeywords]);

  const activeKeyword = useMemo(() => {
    if (!activeId.startsWith(KW_PREFIX)) return null;
    const kw = activeId.slice(KW_PREFIX.length);
    return keywords.find((k) => k.keyword === kw) || { keyword: kw };
  }, [activeId, keywords]);

  const activeList = useMemo(() => {
    if (!activeId.startsWith(LIST_PREFIX)) return null;
    const id = activeId.slice(LIST_PREFIX.length);
    return lists.find((l) => String(l.id) === id) || { id: Number(id), name: "Danh mục" };
  }, [activeId, lists]);

  const filteredKeywords = useMemo(() => {
    const q = sideSearch.trim().toLowerCase();
    if (!q) return keywords;
    return keywords.filter((k) => `${k.keyword || ""}`.toLowerCase().includes(q));
  }, [keywords, sideSearch]);

  const filteredLists = useMemo(() => {
    const q = sideSearch.trim().toLowerCase();
    if (!q) return lists;
    return lists.filter((l) => `${l.name || ""}`.toLowerCase().includes(q));
  }, [lists, sideSearch]);

  /* Cột trái: nhóm thu gọn được (nhớ theo máy) + "Xem thêm" khi nhiều từ khóa */
  const [sideOpen, setSideOpen] = useState({ lists: true, keywords: true });
  useEffect(() => {
    // Đọc sau khi mount (tránh lệch HTML khi render phía server)
    try {
      const saved = JSON.parse(localStorage.getItem("m11.listPages.sideOpen") || "{}");
      if (saved && typeof saved === "object") setSideOpen((prev) => ({ ...prev, ...saved }));
    } catch {
      /* bỏ qua */
    }
  }, []);
  const toggleSide = (k) =>
    setSideOpen((prev) => {
      const next = { ...prev, [k]: !prev[k] };
      try {
        localStorage.setItem("m11.listPages.sideOpen", JSON.stringify(next));
      } catch {
        /* bỏ qua */
      }
      return next;
    });
  const [showAllKeywords, setShowAllKeywords] = useState(false);
  const shownKeywords = useMemo(() => {
    if (sideSearch || showAllKeywords || filteredKeywords.length <= KEYWORD_PREVIEW) return filteredKeywords;
    const head = filteredKeywords.slice(0, KEYWORD_PREVIEW);
    // Từ khóa đang chọn nằm ngoài 5 mục đầu vẫn được hiện
    const act = filteredKeywords.find((k) => activeId === `${KW_PREFIX}${k.keyword}`);
    return act && !head.includes(act) ? [...head, act] : head;
  }, [filteredKeywords, sideSearch, showAllKeywords, activeId]);
  const hiddenKeywordCount = filteredKeywords.length - shownKeywords.length;

  const resolveSourceKeyword = useCallback(
    (id = activeId) => {
      if (!id?.startsWith(KW_PREFIX)) return undefined;
      return id.slice(KW_PREFIX.length) || undefined;
    },
    [activeId],
  );

  const buildQueryParams = useCallback(
    (p = 1, overrides = {}) => {
      const id = overrides.id ?? activeId;
      const kw = (overrides.keyword ?? keyword).trim();
      const info = overrides.infoFilter ?? infoFilter;
      const reg = overrides.regionFilter ?? regionFilter;
      const sourceKw = resolveSourceKeyword(id);
      const listId = id?.startsWith(LIST_PREFIX) ? Number(id.slice(LIST_PREFIX.length)) : null;

      return {
        id,
        sourceKw,
        kw,
        info,
        reg,
        params: {
          page: p,
          page_size: overrides.pageSize ?? pageSize,
          keyword: kw || undefined,
          source_keyword: sourceKw,
          list_id: Number.isFinite(listId) ? listId : undefined,
          no_list: id === NO_LIST_ID ? true : undefined,
          info_filter: info !== "ALL" ? info : undefined,
          region: reg !== "ALL" ? reg : undefined,
          sort_by: "followers",
          sort_dir: "desc",
        },
      };
    },
    [pageSize, keyword, activeId, infoFilter, regionFilter, resolveSourceKeyword],
  );

  const load = useCallback(
    (p = 1, overrides = {}) => {
      const { id, sourceKw, kw, info, reg, params } = buildQueryParams(p, overrides);
      const seq = ++reqSeqRef.current;

      return getScannedPages(params).then((data) => {
        if (seq !== reqSeqRef.current) return;
        let rows = data.items || [];
        let tot = Number(data.total) || 0;

        // Guard: backend cũ bỏ qua source_keyword → lọc client theo tag/từ khóa
        if (sourceKw && rows.length) {
          const norm = sourceKw.replace(/^#+/, "").toLowerCase();
          const matchRow = (r) => {
            const tags = pageTags(r).map((t) => t.replace(/^#+/, "").toLowerCase());
            const sks = (r.source_keywords || []).map((t) =>
              String(t).replace(/^#+/, "").toLowerCase(),
            );
            return (
              tags.includes(norm) ||
              sks.includes(norm) ||
              (r.source_keywords || []).includes(sourceKw)
            );
          };
          const hit = rows.filter(matchRow);
          // Chỉ coi là "chưa lọc" khi hầu hết dòng không khớp từ khóa đang chọn
          if (hit.length < rows.length && hit.length / rows.length < 0.9) {
            rows = hit;
            tot = hit.length;
          }
        }

        // Guard: nếu backend chưa restart để nhận info_filter / region → vẫn lọc đúng chuẩn trên client
        if (info !== "ALL" || reg !== "ALL") {
          const filtered = rows.filter((r) => matchesInfoFilter(r, info) && matchesRegion(r.address, reg));
          if (filtered.length < rows.length) {
            rows = filtered;
            if (tot === (data.items || []).length || tot <= pageSize) {
              tot = filtered.length;
            }
          }
        }

        // Xóa / chuyển hết các mục ở trang cuối (p > 1) → tự lùi về trang cuối còn dữ liệu
        const effPageSize = overrides.pageSize ?? pageSize;
        if (p > 1 && rows.length === 0 && tot > 0) {
          const lastPage = Math.max(1, Math.ceil(tot / effPageSize));
          if (lastPage < p) return load(lastPage, overrides);
        }

        setItems(rows);
        setTotal(tot);
        if (id === ALL_ID && !kw && info === "ALL" && reg === "ALL") {
          setAllPagesTotal(tot);
        }
        setPage(p);
        setSelectedKeys([]);
      }).catch((err) => {
        if (seq !== reqSeqRef.current) return;
        toast.error(`Lỗi tải DS page: ${err.message}`);
      }).finally(() => {
        if (seq === reqSeqRef.current) setLoading(false);
      });
    },
    [buildQueryParams, pageSize],
  );

  // Tự tải lại ngay khi đổi nguồn sidebar, dropdown Tình trạng / Khu vực hoặc số hàng mỗi trang
  useEffect(() => {
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
      searchTimerRef.current = null;
    }
    setLoading(true);
    load(1);
    mountedRef.current = true;
  }, [activeId, infoFilter, regionFilter, pageSize]); // eslint-disable-line react-hooks/exhaustive-deps

  // Tự tìm kiếm tức thì khi gõ vào ô tìm kiếm (debounce 250ms, không cần nhấn Enter)
  useEffect(() => {
    if (!mountedRef.current) return undefined;
    if (skipNextKeywordEffectRef.current) {
      skipNextKeywordEffectRef.current = false;
      return undefined;
    }
    if (searchTimerRef.current) clearTimeout(searchTimerRef.current);
    searchTimerRef.current = setTimeout(() => {
      searchTimerRef.current = null;
      setLoading(true);
      load(1);
    }, 250);
    return () => {
      if (searchTimerRef.current) {
        clearTimeout(searchTimerRef.current);
        searchTimerRef.current = null;
      }
    };
  }, [keyword]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleResetFilters = () => {
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
      searchTimerRef.current = null;
    }
    const hadKeyword = Boolean(keyword);
    const hadDropdown = infoFilter !== "ALL" || regionFilter !== "ALL";
    if (!hadKeyword && !hadDropdown) return;
    if (hadKeyword) {
      skipNextKeywordEffectRef.current = true;
      setKeyword("");
    }
    if (hadDropdown) {
      setInfoFilter("ALL");
      setRegionFilter("ALL");
    } else {
      setLoading(true);
      load(1, { keyword: "", infoFilter: "ALL", regionFilter: "ALL" });
    }
  };

  const reload = (p = 1) => {
    if (searchTimerRef.current) {
      clearTimeout(searchTimerRef.current);
      searchTimerRef.current = null;
    }
    setLoading(true);
    return load(p);
  };

  const selectSource = (id) => {
    if (id === activeId) return;
    setLoading(true);
    setActiveId(id);
  };

  const filteredItems = useMemo(() => {
    return items.filter(
      (r) => matchesInfoFilter(r, infoFilter) && matchesRegion(r.address, regionFilter),
    );
  }, [items, infoFilter, regionFilter]);

  /* Toàn bộ page của danh sách đang xem (mọi trang, đúng bộ lọc) — tải theo lô 1000 */
  const loadAllFiltered = async () => {
    if (total <= filteredItems.length) return filteredItems;
    const batchSize = 1000;
    const collected = [];
    let p = 1;
    let expected = total;
    while (collected.length < expected && p <= 20) {
      const { params, info, reg } = buildQueryParams(p, { pageSize: batchSize });
      const data = await getScannedPages(params);
      const chunk = (data.items || []).filter((r) => matchesInfoFilter(r, info) && matchesRegion(r.address, reg));
      collected.push(...chunk);
      expected = Number(data.total) || collected.length;
      if ((data.items || []).length < batchSize) break;
      p += 1;
    }
    return collected;
  };

  /* Xuất file: hộp thoại chọn Excel / CSV / TXT + phạm vi */
  const [exportScope, setExportScope] = useState(null); // != null → mở hộp thoại, giá trị = phạm vi mặc định
  const handleExport = () => setExportScope(selectedKeys.length ? "selected" : "view");
  /* Toàn bộ page trong kho (không theo cột trái / bộ lọc) — tải theo lô 1000 */
  const loadAllPages = async () => {
    const out = [];
    for (let p = 1; p <= 100; p += 1) {
      const data = await getScannedPages({ page: p, page_size: 1000 });
      const chunk = data.items || [];
      out.push(...chunk);
      if (chunk.length < 1000 || out.length >= (Number(data.total) || 0)) break;
    }
    return out;
  };
  const exportScopes = [
    {
      id: "selected",
      label: "Các page đã chọn",
      count: selectedKeys.length,
      fileName: "danh_sach_page_da_chon",
      getRows: () => filteredItems.filter((r) => selectedKeys.includes(r.page_key)),
    },
    {
      id: "view",
      label: "Danh sách đang xem (mọi trang, theo bộ lọc)",
      count: infoFilter !== "ALL" || regionFilter !== "ALL" ? (total > filteredItems.length ? null : filteredItems.length) : total,
      fileName: "danh_sach_page",
      getRows: loadAllFiltered,
    },
    {
      id: "all",
      label: "Toàn bộ page trong kho",
      count: allPagesTotal ?? null,
      fileName: "danh_sach_page_toan_bo",
      getRows: loadAllPages,
    },
  ];
  const pageTable = (rows) => ({
    headers: ["STT", "Tên Page", "ID Page", "Link", "Danh mục FB", "Tag / Từ khóa", "SĐT", "Email", "Website", "Địa chỉ", "Followers"],
    rows: rows.map((r, i) => [
      i + 1,
      r.page_name || "",
      String(r.page_key || "").replace(/^id:|^user:/, ""),
      r.page_url || "",
      cleanCategory(r.category),
      pageTags(r).join(", "),
      r.phone || "",
      r.email || "",
      r.website || "",
      r.address || "",
      r.follower_count ?? "",
    ]),
    widths: [6, 32, 20, 42, 20, 24, 16, 28, 30, 40, 12],
  });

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
        await updatePageList(editList.id, { name, color: newListColor });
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
      const cat = await createPageList(name, newListColor);
      if (selectedKeys.length) {
        await savePagesToList({ categoryId: cat.id, pageKeys: selectedKeys });
        setSelectedKeys([]);
      }
      const nextId = `${LIST_PREFIX}${cat.id}`;
      if (nextId === activeId) reload(1);
      else selectSource(nextId);
      toast.success(cat.created ? `Đã tạo danh mục “${cat.name}”` : `Danh mục “${cat.name}” đã có — đã mở danh mục này.`);
      setCreateOpen(false);
    } catch (err) {
      toast.error(`Lỗi tạo danh mục: ${err.message}`);
    } finally {
      setCreating(false);
    }
  };

  /* "Chuyển vào danh mục": mở modal chọn / tạo danh mục cho các page đang tick */
  const handleMoveToList = () => {
    if (!selectedKeys.length) return;
    setMoveKeys([...selectedKeys]);
  };

  const handleMoved = () => {
    setSelectedKeys([]);
    reloadLists();
    refreshUnlisted();
    if (activeList || activeId === NO_LIST_ID) reload(page);
  };

  // Đếm lại "Tất cả page" (bảng đang xem có thể là danh mục / tag / có bộ lọc nên total của bảng không dùng được)
  const refreshAllTotal = useCallback(() => {
    countAllPages()
      .then(setAllPagesTotal)
      .catch(() => {});
  }, []);

  const handleRefresh = async () => {
    reloadLists();
    refreshAllTotal();
    refreshUnlisted();
    await loadKeywords();
    reload(1);
  };

  const handleDeleteSelected = async () => {
    const n = await runDelete({
      count: selectedKeys.length,
      noun: "page",
      request: () => deleteScannedPages({ page_keys: selectedKeys }),
    });
    if (n == null) return;
    setSelectedKeys([]);
    await Promise.all([loadKeywords(), reloadLists()]);
    refreshAllTotal();
    refreshUnlisted();
    reload(page);
  };

  /* Đang chọn tag (từ khóa / hashtag): xóa tag + toàn bộ page thuộc tag, có modal xác nhận */
  const handleDeleteKeyword = async (kw, pageCount) => {
    const count = Number(pageCount ?? activeKeyword?.page_count ?? total) || 0;
    const ok = await askConfirm({
      title: "Xóa tag và page liên quan",
      description: (
        <>
          Xóa tag <b>&quot;{kw}&quot;</b> cùng <b>{count.toLocaleString("vi-VN")} page</b> thuộc tag này khỏi kho?
          <br />
          Page cũng bị gỡ khỏi các danh mục đã lưu và khỏi các tag khác (nếu có); lịch sử phiên tìm của tag bị
          xóa. Không thể hoàn tác.
        </>
      ),
      confirmText: "Xóa tag và page",
    });
    if (!ok) return;
    try {
      const res = await deleteSearchKeyword(kw);
      setSelectedKeys([]);
      await Promise.all([loadKeywords(), reloadLists()]);
      refreshAllTotal();
      refreshUnlisted();
      if (activeId === `${KW_PREFIX}${kw}`) selectSource(ALL_ID);
      else reload(page);
      toast.success(`Đã xóa tag "${kw}" và ${Number(res?.deleted_pages || 0).toLocaleString("vi-VN")} page liên quan.`, {
        key: "m11-delete-keyword",
      });
    } catch (err) {
      toast.error(`Lỗi xóa tag: ${err?.response?.data?.detail || err.message}`);
    }
  };

  /* Xóa một danh mục đã lưu (menu ⋮ trên thẻ danh mục) */
  const deleteList = async (l) => {
    const ok = await askConfirm({
      title: "Xóa danh mục",
      description: `Xóa danh mục "${l.name}"? Các page trong kho vẫn giữ nguyên.`,
      confirmText: "Xóa danh mục",
    });
    if (!ok) return;
    try {
      await deletePageList(l.id);
      if (activeId === `${LIST_PREFIX}${l.id}`) selectSource(ALL_ID);
      else if (activeId === NO_LIST_ID) reload(1);
      toast.success(`Đã xóa danh mục "${l.name}".`);
    } catch (err) {
      toast.error(`Lỗi xóa danh mục: ${err.message}`);
    }
  };

  const hasActiveFilter = Boolean(
    keyword.trim() || infoFilter !== "ALL" || regionFilter !== "ALL",
  );
  const allSelected = filteredItems.length > 0 && selectedKeys.length === filteredItems.length;

  /* Kéo chuột trên bảng để chọn nhiều page (Ctrl giữ lựa chọn cũ, Shift + click chọn dải) */
  const visibleKeys = useMemo(() => filteredItems.map((r) => r.page_key).filter(Boolean), [filteredItems]);
  const drag = useDragRowSelect({
    ids: visibleKeys,
    isSelected: (k) => selectedKeys.includes(k),
    onSet: setSelectedKeys,
    onToggle: (k) => setSelectedKeys((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k])),
  });
  const setTableBox = useCallback(
    (el) => {
      tableBoxRef.current = el;
      drag.setContainer(el);
    },
    [drag.setContainer], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const detailTitle =
    activeKeyword?.keyword || activeList?.name || (activeId === NO_LIST_ID ? "Chưa có danh mục" : "Tất cả page");

  return (
    <div className="pb-8">
      <ListPageHeader
        title="Danh sách page quét"
        subtitle="Kho Fanpage đã quét — SĐT, email, website, địa chỉ."
        actionHref="/scanner/search"
        actionLabel="Quét thêm"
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
            searchPlaceholder="Tìm từ khóa / danh mục…"
            // Cuộn trang vẫn giữ cột danh mục trong tầm nhìn (main của AppShell là vùng cuộn)
            className="lg:sticky lg:top-0"
            headerRight={
              <Button type="button" size="sm" className="h-7 gap-1 text-[10px]" onClick={openCreateList}>
                <Plus className="size-3" /> Thêm
              </Button>
            }
          >
            {/* Bộ lọc hệ thống */}
            <SideNavItem
              active={activeId === ALL_ID}
              onClick={() => selectSource(ALL_ID)}
              title="Tất cả page"
              tooltip="Toàn bộ page trong kho quét"
              icon={<Layers className="size-3.5 text-slate-500" />}
              badge={
                allPagesTotal != null
                  ? allPagesTotal.toLocaleString("vi-VN")
                  : activeId === ALL_ID && !hasActiveFilter
                    ? Number(total).toLocaleString("vi-VN")
                    : undefined
              }
            />
            {!sideSearch || "chưa có danh mục".includes(sideSearch.trim().toLowerCase()) ? (
              <SideNavItem
                active={activeId === NO_LIST_ID}
                onClick={() => selectSource(NO_LIST_ID)}
                title="Chưa có danh mục"
                tooltip="Page chưa thuộc tag hay danh mục nào (vd quét theo link / tệp)"
                icon={<CircleDashed className="size-3.5 text-slate-400" />}
                badge={unlistedCount != null ? unlistedCount.toLocaleString("vi-VN") : undefined}
              />
            ) : null}

            <SideDivider />
            <SideSection
              title="Danh mục đã lưu"
              count={lists.length}
              open={sideOpen.lists || Boolean(sideSearch)}
              onToggle={() => toggleSide("lists")}
            >
              {filteredLists.map((l) => (
                <SideNavItem
                  key={l.id}
                  active={activeId === `${LIST_PREFIX}${l.id}`}
                  onClick={() => selectSource(`${LIST_PREFIX}${l.id}`)}
                  title={l.name}
                  tooltip={`${l.name} · ${(l.page_count || 0).toLocaleString("vi-VN")} page`}
                  icon={<span className="size-2.5 rounded-full" style={{ backgroundColor: pageListColor(l) }} />}
                  badge={(l.page_count || 0).toLocaleString("vi-VN")}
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
              title="Từ khóa đã tìm"
              count={keywords.length}
              open={sideOpen.keywords || Boolean(sideSearch)}
              onToggle={() => toggleSide("keywords")}
            >
              {shownKeywords.map((k) => {
                const isTag = k.source_type === "HASHTAG";
                return (
                  <SideNavItem
                    key={`kw-${k.keyword}`}
                    active={activeId === `${KW_PREFIX}${k.keyword}`}
                    onClick={() => selectSource(`${KW_PREFIX}${k.keyword}`)}
                    title={isTag ? String(k.keyword).replace(/^#/, "") : k.keyword}
                    tooltip={`${k.keyword} · ${k.session_count || 1} phiên ${isTag ? "hashtag" : "tìm kiếm"}`}
                    icon={
                      isTag ? (
                        <Hash className="size-3.5 text-violet-500" />
                      ) : (
                        <Search className="size-3.5 text-sky-500" />
                      )
                    }
                    badge={(k.page_count || 0).toLocaleString("vi-VN")}
                    menu={() => (
                      <CategoryMenuButton
                        label={`Tùy chọn ${k.keyword}`}
                        deleteLabel="Xóa tag"
                        onDelete={() => handleDeleteKeyword(k.keyword, k.page_count)}
                      />
                    )}
                  />
                );
              })}
              {hiddenKeywordCount > 0 ? (
                <button
                  type="button"
                  onClick={() => setShowAllKeywords(true)}
                  className="w-full rounded-md px-2.5 py-1.5 text-left text-[11px] font-semibold text-primary hover:bg-slate-50"
                >
                  Xem thêm {hiddenKeywordCount.toLocaleString("vi-VN")} từ khóa
                </button>
              ) : null}
              {showAllKeywords && !sideSearch && filteredKeywords.length > KEYWORD_PREVIEW ? (
                <button
                  type="button"
                  onClick={() => setShowAllKeywords(false)}
                  className="w-full rounded-md px-2.5 py-1.5 text-left text-[11px] font-semibold text-slate-500 hover:bg-slate-50"
                >
                  Thu gọn
                </button>
              ) : null}
              {!keywords.length && !sideSearch ? (
                <p className="px-2.5 py-1.5 text-[11px] text-slate-400">Chưa có từ khóa — chạy Quét thông tin page trước.</p>
              ) : null}
            </SideSection>

            {!filteredKeywords.length && !filteredLists.length && sideSearch ? (
              <p className="px-2 py-6 text-center text-[11px] text-slate-400">Không khớp từ khóa / danh mục.</p>
            ) : null}
          </ListSidePanel>
        }
      >
        {/* Không overflow-hidden: sẽ chặn sticky của phần đầu */}
        <Card className="border-slate-200 shadow-sm">
          {/* Phần đầu (tiêu đề, nút, bộ lọc, thanh chọn) dính trên cùng, thẳng hàng cột danh mục. main có p-6 →
              khe 24px phía trên; khi đang dính thì dải ::before màu nền phủ khe đó */}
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
              <h2 className="font-heading text-sm font-bold text-slate-800">{detailTitle}</h2>
              <p className="mt-0.5 text-[11px] text-slate-400">
                {hasActiveFilter ? "Khớp bộ lọc: " : "Tổng số Page đã lưu: "}
                <strong className="text-slate-700">{Number(total).toLocaleString("vi-VN")} Page</strong>
                {activeKeyword ? " theo từ khóa" : activeList ? " trong danh mục" : ""}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button type="button" size="sm" variant="outline" className="h-8 gap-1.5 text-[11px]" onClick={handleRefresh}>
                <RefreshCw className="size-3.5" /> Làm mới
              </Button>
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

          <div className="flex flex-wrap items-center gap-3 px-5 py-3">
            <div className="relative min-w-[220px] flex-1">
              <Input
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && reload(1)}
                placeholder="Tìm theo Tên Page, ID Page, Số điện thoại hoặc Email…"
                className="h-9 text-[11px]"
              />
            </div>
            <select
              value={infoFilter}
              onChange={(e) => setInfoFilter(e.target.value)}
              className="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-medium text-slate-700 outline-none"
            >
              <option value="ALL">Tình trạng: Tất cả thông tin</option>
              <option value="HAS_PHONE">Có Số điện thoại</option>
              <option value="HAS_EMAIL">Có Email</option>
              <option value="HAS_BOTH">Đầy đủ SĐT &amp; Email</option>
              <option value="HAS_WEBSITE">Có Website</option>
              <option value="NO_CONTACT">Chưa có SĐT &amp; Email</option>
            </select>
            <select
              value={regionFilter}
              onChange={(e) => setRegionFilter(e.target.value)}
              className="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-medium text-slate-700 outline-none"
            >
              <option value="ALL">Khu vực: Toàn quốc</option>
              <optgroup label="Thành phố trực thuộc TW (6)">
                {VN_PROVINCES_34.cities.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </optgroup>
              <optgroup label="Các tỉnh (28)">
                {VN_PROVINCES_34.provinces.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </optgroup>
              <option value="NO_ADDRESS">Chưa có địa chỉ</option>
            </select>
            {hasActiveFilter ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-9 gap-1.5 text-[11px] text-slate-600 hover:text-slate-900"
                onClick={handleResetFilters}
              >
                <RotateCcw className="size-3.5" /> Xóa bộ lọc
              </Button>
            ) : null}
          </div>

          <div className="flex items-center gap-3 px-5 pb-2">
            <label className="inline-flex items-center gap-2 text-[11px] text-slate-600">
              <Checkbox checked={allSelected} onCheckedChange={(c) => setSelectedKeys(c ? filteredItems.map((r) => r.page_key) : [])} />
              Chọn tất cả
            </label>
            {selectedKeys.length > 0 ? (
              <span className="text-[11px] text-slate-400">
                Đã chọn {selectedKeys.length} / {filteredItems.length} page
              </span>
            ) : null}
          </div>

          <div className="px-5">
            <SelectionBar
              count={selectedKeys.length}
              onExport={handleExport}
              onMoveCategory={handleMoveToList}
              onDelete={handleDeleteSelected}
            />
          </div>
          </div>

          {/* Vừa khung: bỏ overflow để tiêu đề cột dính theo trang ngay dưới phần đầu; không vừa: cuộn ngang */}
          <div ref={setTableBox} className={tableFits ? "overflow-visible" : "overflow-x-auto"}>
            <table className="w-full min-w-[1280px] text-left text-[11px]">
              <thead
                className={`z-20 bg-slate-50 text-slate-500 ${tableFits ? "sticky" : ""}`}
                style={tableFits ? { top: headHeight } : undefined}
              >
                <tr className="border-b border-slate-200">
                  <th className="w-10 px-4 py-3" />
                  <th className="w-12 px-3 py-3 font-semibold">STT</th>
                  <th className="px-3 py-3 font-semibold">TÊN PAGE</th>
                  <th className="px-3 py-3 font-semibold">LINK PAGE</th>
                  <th className="px-3 py-3 font-semibold">DANH MỤC FB</th>
                  <th className="px-3 py-3 font-semibold">TAG / TỪ KHÓA</th>
                  <th className="px-3 py-3 font-semibold">SỐ ĐIỆN THOẠI</th>
                  <th className="px-3 py-3 font-semibold">EMAIL</th>
                  <th className="px-3 py-3 font-semibold">WEBSITE</th>
                  <th className="px-3 py-3 font-semibold">VỊ TRÍ / ĐỊA CHỈ</th>
                  <th className="px-3 py-3 font-semibold">FOLLOWERS</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <TableLoading colSpan={11} />
                ) : filteredItems.length === 0 ? (
                  <TableEmpty
                    colSpan={11}
                    message={
                      hasActiveFilter
                        ? "Không tìm thấy page phù hợp với bộ lọc."
                        : "Chưa có page — chạy Quét thông tin page trước."
                    }
                  />
                ) : (
                  filteredItems.map((r, idx) => {
                    const selected = selectedKeys.includes(r.page_key);
                    const cat = cleanCategory(r.category);
                    const tags = pageTags(r);
                    return (
                      <tr
                        key={r.page_key || r.id}
                        {...drag.rowProps(r.page_key)}
                        className={`cursor-pointer ${selected ? "bg-blue-50/50" : "hover:bg-slate-50"}`}
                      >
                        <td className="px-4 py-2.5" data-no-row-selection onClick={(e) => e.stopPropagation()}>
                          <Checkbox
                            checked={selected}
                            onCheckedChange={(c) =>
                              setSelectedKeys((prev) =>
                                c ? [...prev, r.page_key] : prev.filter((k) => k !== r.page_key),
                              )
                            }
                          />
                        </td>
                        <td className="px-3 py-2.5 font-mono text-slate-400">
                          {String((page - 1) * pageSize + idx + 1).padStart(2, "0")}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="flex items-center gap-2">
                            <Avatar className="size-8 border border-slate-200">
                              {r.avatar_url && <AvatarImage src={r.avatar_url} />}
                              <AvatarFallback className={AVATAR_COLORS[idx % AVATAR_COLORS.length]}>
                                {initialsOf(r.page_name || "FB")}
                              </AvatarFallback>
                            </Avatar>
                            <div className="min-w-0">
                              <div className="flex items-center gap-1">
                                <span className="max-w-[160px] truncate font-semibold text-slate-800">
                                  {r.page_name || "—"}
                                </span>
                                {r.is_verified === true && <BadgeCheck className="size-3.5 shrink-0 text-blue-500" />}
                              </div>
                              <div className="font-mono text-[10px] text-slate-400">
                                UID: {String(r.page_key || r.id || "").replace(/^id:|^user:/, "")}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          {r.page_url ? (
                            <a
                              href={r.page_url}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex max-w-[180px] items-center gap-1 truncate text-primary hover:underline"
                            >
                              {String(r.page_url).replace(/^https?:\/\/(m\.|www\.)?facebook\.com\//, "fb.com/")}
                              <ExternalLink className="size-3 shrink-0" />
                            </a>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {cat ? (
                            <span className="line-clamp-2 max-w-[140px]" title={cat}>
                              {cat}
                            </span>
                          ) : (
                            <span className="italic text-slate-300">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          {tags.length ? (
                            <div className="flex max-w-[200px] flex-wrap gap-1">
                              {tags.slice(0, 4).map((t) => (
                                <span
                                  key={t}
                                  className="inline-flex rounded-md border border-sky-200 bg-sky-50 px-1.5 py-0.5 text-[10px] font-medium text-sky-700"
                                  title={t}
                                >
                                  {t.startsWith("#") ? t : t}
                                </span>
                              ))}
                              {tags.length > 4 ? (
                                <span className="text-[10px] text-slate-400">+{tags.length - 4}</span>
                              ) : null}
                            </div>
                          ) : (
                            <span className="italic text-slate-300">—</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          {r.phone ? (
                            <span className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700">
                              <Phone className="size-3" />
                              {r.phone}
                            </span>
                          ) : (
                            <span className="italic text-slate-300">Chưa cập nhật</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {r.email || <span className="italic text-slate-300">Chưa cập nhật</span>}
                        </td>
                        <td className="px-3 py-2.5">
                          {r.website ? (
                            <a
                              href={r.website.startsWith("http") ? r.website : `https://${r.website}`}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-block max-w-[120px] truncate text-primary hover:underline"
                            >
                              {String(r.website).replace(/^https?:\/\//, "")}
                            </a>
                          ) : (
                            <span className="italic text-slate-300">Chưa cập nhật</span>
                          )}
                        </td>
                        <td className="px-3 py-2.5 text-slate-600">
                          {r.address || <span className="italic text-slate-300">Chưa cập nhật</span>}
                        </td>
                        <td className="px-3 py-2.5 font-semibold text-emerald-700">
                          {r.follower_count != null ? Number(r.follower_count).toLocaleString("vi-VN") : "—"}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <ListPagination
            page={page}
            pageSize={pageSize}
            total={total}
            onPageChange={(p) => reload(p)}
            onPageSizeChange={setPageSize}
          />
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
        title={editList ? "Sửa danh mục Page" : "Thêm mới danh mục Page"}
        label="Tên danh mục Page"
        submitLabel={editList ? "Lưu thay đổi" : "Tạo danh mục"}
        busyLabel={editList ? "Đang lưu…" : "Đang tạo…"}
        placeholder="Ví dụ: Mỹ phẩm Hà Nội..."
        maxLength={255}
        takenNames={lists.filter((l) => l.id !== editList?.id).map((l) => l.name)}
        busy={creating}
      />

      <ExportFileModal
        open={exportScope !== null}
        onClose={() => setExportScope(null)}
        title="Xuất danh sách page"
        scopes={exportScopes}
        defaultScope={exportScope}
        toTable={pageTable}
        lineOf={(r) => String(r.page_key || "").replace(/^id:|^user:/, "")}
        txtLabel="Danh sách ID Page (.txt)"
        baseName="danh_sach_page"
        sheetName="Page"
        noun="page"
      />

      <SavePageListModal
        isOpen={moveKeys !== null}
        onClose={() => setMoveKeys(null)}
        pageKeys={moveKeys || []}
        sourceCategoryId={activeList?.id ?? null}
        sourceCategoryName={activeList?.name || ""}
        itemNames={Object.fromEntries(items.map((r) => [r.page_key, r.page_name || r.page_key]))}
        onSaved={handleMoved}
      />
    </div>
  );
}
