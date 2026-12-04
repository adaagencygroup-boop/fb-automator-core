import React, { useRef, useState, useMemo, useEffect } from "react";
import {
  Search,
  FileUp,
  ClipboardPaste,
  Download,
  FileText,
  Check,
  RotateCw,
  Trash2,
  ListFilter,
  ExternalLink,
  AlertCircle,
  Loader2,
  Globe,
  Lock,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { attachDragSelection } from "../../shared/drag-selection";
import { toast } from "@/lib/toast";
import CustomSelect from "@/components/ui/custom-select";
import { SectionCard } from "../../shared/components";
import {
  parseGroupFileSource,
  searchGroupSource,
  downloadGroupTemplate,
} from "../../service";

function normalizeCountNumber(rawNum) {
  const cleaned = String(rawNum || "").trim();
  if (!cleaned) return 0;
  if (/^\d{1,3}(?:[.,]\d{3})+$/.test(cleaned)) {
    return Number.parseFloat(cleaned.replace(/[.,]/g, "")) || 0;
  }
  return Number.parseFloat(cleaned.replace(",", ".")) || 0;
}

function parseMemberCount(value) {
  const text = String(value || "").trim();
  if (!text || text === "—") return 0;

  const abbr = text.match(
    /(?<!\d)(\d+(?:[.,]\d+)*)\s*(k|nghìn|nghin|ngàn|ngan|m|triệu|trieu|tr|b|tỷ|ty)(?![a-zA-Z\u00C0-\u1EF9])/i
  );
  if (abbr) {
    const amount = normalizeCountNumber(abbr[1]);
    const unit = abbr[2].toLowerCase();
    if (["b", "tỷ", "ty"].includes(unit)) return amount * 1_000_000_000;
    if (["m", "triệu", "trieu", "tr"].includes(unit)) return amount * 1_000_000;
    return amount * 1_000;
  }

  const plain = text.match(/(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d+)(?!\d)/);
  if (!plain) return 0;
  return Number.parseInt(plain[1].replace(/[.,]/g, ""), 10) || 0;
}

function parseDailyPostFrequency(value) {
  const raw = String(value || "").trim();
  if (!raw || raw === "—") return null;

  const numMatch = raw.match(
    /(?<!\d)(\d+(?:[.,]\d+)*)(?:\s*(k|nghìn|nghin|ngàn|ngan))?(?![a-zA-Z\u00C0-\u1EF9])/i
  );
  if (!numMatch) return null;
  let count = normalizeCountNumber(numMatch[1]);
  if (numMatch[2]) count *= 1_000;

  const lowered = raw.toLowerCase();
  if (/\b(ngày|ngay|day|days|hôm nay|hom nay|today|24\s*giờ|24\s*hours?|24h)\b/.test(lowered)) {
    return count;
  }
  if (/\b(tuần|tuan|week|weeks)\b/.test(lowered)) {
    return count / 7;
  }
  if (/\b(tháng|thang|month|months)\b/.test(lowered)) {
    return count / 30;
  }
  if (/\b(năm|nam|year|years)\b/.test(lowered)) {
    return count / 365;
  }
  return null;
}

/**
 * ============================================================================
 * MODULE 07 - BƯỚC 3: NGUỒN NHÓM FACEBOOK (GroupSourceSection)
 * Kế thừa nghiệp vụ từ FaceBook_Post_Group.py:
 * 1. Đọc danh sách nhóm từ File link nhóm (.txt, .csv) - tương ứng self.btn_group_file
 *    - Gọi Backend (/api/groups/source/upload và /api/groups/source/parse)
 *    - Tách query param '?', loại bỏ ký tự rác, khử trùng lặp và loại link hỏng
 *    - Kiểm tra lịch sử đã đăng nhóm (group_session_logs)
 * 2. Tìm kiếm nhóm theo Từ khóa - tương ứng self.txt_keyword
 *    - Tìm kiếm qua Backend /api/groups/source/search theo từ khóa chủ đề
 *    - Bộ lọc số lượng thành viên (> 10K, > 50K, > 100K TV) và loại nhóm (công khai / riêng tư)
 * ============================================================================
 */
export default function GroupSourceSection({
  groupSource = "file",
  setGroupSource,
  groupFile,
  setGroupFile,
  groupSearch = "",
  setGroupSearch,
  groupFilter = "",
  setGroupFilter,
  selectedGroupKeys = [],
  setSelectedGroupKeys,
  customGroups = [],
  setCustomGroups,
  selectedAccountKeys = [],
  accounts = [],
  isLocked = false,
  stepNumber = "4",
}) {
  const groupFileInputRef = useRef(null);
  // Bộ lọc phục vụ Quét Nhóm (gọi API tìm kiếm Facebook)
  const [maxResults, setMaxResults] = useState("10");
  const [searchMemberFilter, setSearchMemberFilter] = useState("all");
  const [searchGroupTypeFilter, setSearchGroupTypeFilter] = useState("all");
  const [searchFrequencyFilter, setSearchFrequencyFilter] = useState("all");
  const [searchMembershipFilter, setSearchMembershipFilter] = useState("all");

  // Bộ lọc độc lập cho bảng kết quả hiện có (client-side)
  const [memberFilter, setMemberFilter] = useState("all");
  const [groupTypeFilter, setGroupTypeFilter] = useState("all");
  const [frequencyFilter, setFrequencyFilter] = useState("all");
  const [membershipFilter, setMembershipFilter] = useState("all");
  const [isFileProcessing, setIsFileProcessing] = useState(false);
  const [importProgress, setImportProgress] = useState(null);
  const [pastedLinks, setPastedLinks] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  const [hasSearched, setHasSearched] = useState(false);
  const [showSearchFilters, setShowSearchFilters] = useState(false);
  const [showResultFilters, setShowResultFilters] = useState(false);

  // Danh sách các tài khoản đã chọn ở Bước 2 để quét nhóm (ưu tiên tài khoản đầu, tự động dự phòng các tài khoản tiếp theo).
  const selectedScrapingAccounts = useMemo(() => {
    const accountList = accounts || [];
    const seen = new Set();
    const resolved = [];
    for (const selectedKey of selectedAccountKeys || []) {
      const match = accountList.find(
        (account) => account.key === selectedKey || account.uid === selectedKey
      );
      if (match && match.uid && !seen.has(match.uid)) {
        seen.add(match.uid);
        resolved.push(match);
      }
    }
    return resolved;
  }, [selectedAccountKeys, accounts]);

  const activeScrapingAccount = selectedScrapingAccounts[0] || null;

  // Danh sách nhóm đang hiển thị: dữ liệu thật từ Backend (file hoặc search/thủ công)
  const baseGroups = useMemo(() => {
    if (groupSource === "file" || groupSource === "paste") {
      return groupFile?.groups || [];
    }
    return customGroups || [];
  }, [groupSource, groupFile, customGroups]);

  // Bộ lọc tìm kiếm, số lượng thành viên, loại nhóm và tần suất bài viết
  const filteredGroups = useMemo(() => {
    return baseGroups.filter((group) => {
      // Lọc theo từ khóa tìm kiếm nhanh trong bảng
      const query = groupFilter.trim().toLowerCase();
      const matchQuery =
        !query ||
        `${group.name || ""} ${group.url || ""} ${group.uid || ""}`.toLowerCase().includes(query);

      // Lọc theo số lượng thành viên
      let matchMember = true;
      const memberCount = parseMemberCount(group.members);
      if (memberFilter === "10k") matchMember = memberCount >= 10_000;
      else if (memberFilter === "50k") matchMember = memberCount >= 50_000;
      else if (memberFilter === "100k") matchMember = memberCount >= 100_000;

      // Lọc theo loại nhóm (công khai / riêng tư)
      let matchType = true;
      const privacy = String(group.privacy || "").trim().toLowerCase();
      if (groupTypeFilter === "public") matchType = ["public", "công khai", "cong khai"].includes(privacy);
      else if (groupTypeFilter === "private") matchType = ["private", "closed", "riêng tư", "rieng tu", "kiểm duyệt", "kiem duyet"].includes(privacy);

      let matchMembership = true;
      const membershipStatus = String(group.membership_status || "").trim().toLowerCase();
      if (membershipFilter === "joined") {
        matchMembership = ["joined", "member", "đã tham gia", "da tham gia"].includes(membershipStatus);
      } else if (membershipFilter === "not_joined") {
        matchMembership = ["not_joined", "not joined", "not a member", "chưa tham gia", "chua tham gia"].includes(membershipStatus);
      }

      // Lọc theo tần suất bài viết / ngày (quy đổi tuần/tháng về số bài mỗi ngày)
      let matchFrequency = true;
      if (frequencyFilter !== "all") {
        const targetFreq = Number.parseInt(frequencyFilter, 10);
        if (!Number.isNaN(targetFreq)) {
          const dailyRate = parseDailyPostFrequency(group.frequency);
          matchFrequency = dailyRate !== null && dailyRate >= targetFreq;
        }
      }

      return matchQuery && matchMember && matchType && matchMembership && matchFrequency;
    });
  }, [baseGroups, groupFilter, memberFilter, groupTypeFilter, membershipFilter, frequencyFilter]);

  const activeResultFilterCount = [
    memberFilter,
    groupTypeFilter,
    frequencyFilter,
    membershipFilter,
  ].filter((value) => value !== "all").length;
  const activeSearchFilterCount =
    [
      searchMemberFilter,
      searchGroupTypeFilter,
      searchFrequencyFilter,
      searchMembershipFilter,
    ].filter((value) => value !== "all").length + (maxResults !== "10" ? 1 : 0);

  // A filter must affect the groups sent to the campaign as well as the visible rows.
  useEffect(() => {
    const filtersActive = Boolean(groupFilter.trim()) || activeResultFilterCount > 0;
    if (!filtersActive || !baseGroups.length) return;
    const visibleKeys = new Set(filteredGroups.map((group) => group.key));
    setSelectedGroupKeys((current) => current.filter((key) => visibleKeys.has(key)));
  }, [groupFilter, activeResultFilterCount, baseGroups.length, filteredGroups, setSelectedGroupKeys]);

  // Chỉ hiện bảng khi đã có nhóm, đang xử lý, hoặc vừa hoàn tất một lượt tìm kiếm.
  // Ở chế độ file, chưa tải/gắn link nhóm thì ẩn toàn bộ khung bảng trống.
  const shouldShowGroupTable =
    baseGroups.length > 0 ||
    ((groupSource === "file" || groupSource === "paste") && Boolean(groupFile)) ||
    isFileProcessing ||
    isSearching ||
    (groupSource === "search" && hasSearched);

  // Toggle chọn 1 nhóm
  const toggleGroup = (key, checked) => {
    setSelectedGroupKeys((current) =>
      checked ? [...new Set([...current, key])] : current.filter((item) => item !== key)
    );
  };

  const tableContainerRef = useRef(null);
  const rowsRef = useRef(filteredGroups);
  const selectedKeysRef = useRef(selectedGroupKeys);

  useEffect(() => {
    rowsRef.current = filteredGroups;
    selectedKeysRef.current = selectedGroupKeys;
  }, [filteredGroups, selectedGroupKeys]);

  // Gắn cơ chế drag-to-select (giữ chuột kéo để lướt chọn nhiều nhóm liên tục)
  useEffect(() => {
    if (!tableContainerRef.current) return;
    return attachDragSelection(tableContainerRef.current, {
      getVisibleKeys: () => rowsRef.current.map((row) => row.key),
      getSelectedKeys: () => selectedKeysRef.current,
      onSelectionChange: (keys) => {
        selectedKeysRef.current = keys;
        setSelectedGroupKeys(keys);
      },
      disabled: isFileProcessing || isSearching,
    });
  }, [isFileProcessing, isSearching, setSelectedGroupKeys]);

  // Click vào dòng nhóm để toggle chọn nhanh
  const handleRowClick = (groupKey, event) => {
    if (event.target.closest("button, input, select, textarea, a, [role='button']")) return;
    const isCurrentlySelected = selectedGroupKeys.includes(groupKey);
    toggleGroup(groupKey, !isCurrentlySelected);
  };

  // Chọn tất cả nhóm trong kết quả lọc
  const handleSelectAll = () => {
    setSelectedGroupKeys(filteredGroups.map((g) => g.key));
  };

  // Xóa 1 nhóm khỏi danh sách
  const handleRemoveSingleGroup = (key) => {
    toggleGroup(key, false);
    if (setCustomGroups) {
      setCustomGroups((current) => (current || []).filter((g) => g.key !== key));
    }
    if (groupFile?.groups) {
      const remaining = groupFile.groups.filter((g) => g.key !== key);
      setGroupFile({
        ...groupFile,
        groups: remaining,
        validGroupsCount: remaining.length,
      });
    }
  };

  // Quét tìm nhóm theo từ khóa qua Backend (dữ liệu nhóm Facebook thật)
  const handleSearchGroups = async () => {
    if (!activeScrapingAccount) {
      toast.warning("Hãy chọn ít nhất một tài khoản ở Bước 2 trước khi quét nhóm.", "CHƯA CHỌN TÀI KHOẢN");
      return;
    }

    const keyword = groupSearch?.trim();
    if (!keyword) {
      toast.info("Vui lòng nhập từ khóa tìm nhóm Facebook", "TÌM NHÓM");
      return;
    }
    setHasSearched(true);
    setIsSearching(true);
    try {
      const res = await searchGroupSource({
        keyword,
        max_results: Number(maxResults) || 10,
        member_filter: searchMemberFilter,
        group_type: searchGroupTypeFilter,
        frequency_filter: searchFrequencyFilter,
        membership_filter: searchMembershipFilter,
        account_uid: activeScrapingAccount.uid,
        account_uids: selectedScrapingAccounts.map((acc) => acc.uid).filter(Boolean),
      });
      const foundGroups = res?.groups || [];
      if (setGroupFilter) setGroupFilter("");
      setMemberFilter("all");
      setGroupTypeFilter("all");
      setFrequencyFilter("all");
      setMembershipFilter("all");
      if (foundGroups.length > 0) {
        if (setCustomGroups) setCustomGroups(foundGroups);
        setSelectedGroupKeys(foundGroups.map((g) => g.key));
        toast.success(
          `Đã tìm thấy ${foundGroups.length} nhóm Facebook thật phù hợp cho "${keyword}" (tối đa ${maxResults} nhóm)`,
          "TÌM NHÓM THÀNH CÔNG"
        );
      } else {
        if (setCustomGroups) setCustomGroups([]);
        setSelectedGroupKeys([]);
        toast.info(
          `Không tìm thấy nhóm phù hợp cho từ khóa "${keyword}". Hãy thử từ khóa khác hoặc điều chỉnh bộ lọc.`,
          "KẾT QUẢ TÌM KIẾM"
        );
      }
    } catch (err) {
      console.error("Backend search group error:", err);
      toast.error(
        `Lỗi tìm kiếm nhóm: ${err.message || "Không kết nối được Backend"}`,
        "LỖI TÌM NHÓM"
      );
    } finally {
      setIsSearching(false);
    }
  };


  const processGroupLinks = async (content, name, size = 0) => {
    const lines = content
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith("#"));
    if (!lines.length) {
      toast.warning("Danh sách chưa có link nhóm.", "NGUỒN NHÓM");
      return;
    }

    setIsFileProcessing(true);
    setGroupFile(null);
    setSelectedGroupKeys([]);
    setImportProgress(null);
    try {
      const res = await parseGroupFileSource({
        content: lines.join("\n"),
        filter_posted: false,
        account_uid: activeScrapingAccount?.uid || undefined,
        account_uids: selectedScrapingAccounts.map((account) => account.uid).filter(Boolean),
      });
      if (!Array.isArray(res?.groups)) {
        throw new Error("Máy chủ không trả về danh sách nhóm hợp lệ.");
      }

      const groups = res.groups;
      const invalidCount = res.invalid_count ?? 0;
      const dedupCount = res.dedup_count ?? 0;
      const alreadyPostedCount = res.already_posted_count ?? 0;

      setGroupFile({
        name,
        size,
        status: "valid",
        dedupCount,
        invalidCount,
        unverifiedCount: res.unverified_count ?? groups.filter((group) => !group.verified).length,
        validGroupsCount: groups.length,
        alreadyPostedCount,
        groups,
      });
      setSelectedGroupKeys(groups.map((group) => group.key));

      if (groups.length) {
        const unverifiedCount = res.unverified_count ?? groups.filter((group) => !group.verified).length;
        toast.success(
          `Đã kiểm tra ${groups.length} nhóm: lấy được thông tin ${groups.length - unverifiedCount} nhóm${unverifiedCount ? `, chưa lấy được thông tin ${unverifiedCount} nhóm` : ""}${invalidCount ? `, ${invalidCount} đường dẫn không hợp lệ` : ""}${dedupCount ? `, ${dedupCount} đường dẫn trùng` : ""}.`,
          "QUÉT NHÓM THÀNH CÔNG"
        );
      } else {
        toast.info(
          `Không có nhóm hợp lệ (${invalidCount} đường dẫn không hợp lệ).`,
          "KẾT QUẢ QUÉT NHÓM"
        );
      }
    } catch (error) {
      console.error("Group import failed:", error);
      toast.error(`Lỗi kiểm tra danh sách nhóm: ${error.message}`, "LỖI QUÉT NHÓM");
    } finally {
      setIsFileProcessing(false);
      setImportProgress(null);
    }
  };

  const processGroupFile = async (file) => {
    if (!file) return;
    try {
      let content;
      if (/\.xlsx$/i.test(file.name)) {
        const XLSX = await import("xlsx");
        const workbook = XLSX.read(await file.arrayBuffer(), { type: "array" });
        content = workbook.SheetNames.flatMap((sheetName) =>
          XLSX.utils.sheet_to_json(workbook.Sheets[sheetName], { header: 1 }).flat()
        ).filter((cell) => typeof cell === "string" || typeof cell === "number").join("\n");
      } else {
        content = await file.text();
      }
      await processGroupLinks(content, file.name, file.size);
    } catch (error) {
      toast.error(`Không thể đọc tệp nhóm: ${error.message}`, "LỖI ĐỌC TỆP");
    }
  };

  const handleGroupFileChange = (event) => {
    const file = event.target.files?.[0];
    if (file) processGroupFile(file);
  };

  const handleGroupFileDrop = (event) => {
    event.preventDefault();
    const file = event.dataTransfer.files?.[0];
    if (file) processGroupFile(file);
  };

  // Tải tệp mẫu trực tiếp từ Backend endpoint /api/groups/source/template
  const handleDownloadTemplate = async () => {
    try {
      await downloadGroupTemplate();
      toast.success("Đang tải tệp mẫu đường dẫn nhóm từ hệ thống...", "TẢI TỆP MẪU");
    } catch (err) {
      toast.error(`Không thể tải tệp mẫu: ${err.message}`, "LỖI TẢI TỆP");
    }
  };

  // Xóa tệp nhóm hiện tại
  const handleRemoveGroupFile = () => {
    setGroupFile(null);
    setSelectedGroupKeys([]);
    if (groupFileInputRef.current) {
      groupFileInputRef.current.value = "";
    }
    toast.info("Đã xóa tệp danh sách nhóm", "THÔNG BÁO");
  };

  const renderGroupFilters = (className, includeMaxResults = false) => {
    const currentMember = includeMaxResults ? searchMemberFilter : memberFilter;
    const setCurrentMember = includeMaxResults ? setSearchMemberFilter : setMemberFilter;
    const currentFrequency = includeMaxResults ? searchFrequencyFilter : frequencyFilter;
    const setCurrentFrequency = includeMaxResults ? setSearchFrequencyFilter : setFrequencyFilter;
    const currentGroupType = includeMaxResults ? searchGroupTypeFilter : groupTypeFilter;
    const setCurrentGroupType = includeMaxResults ? setSearchGroupTypeFilter : setGroupTypeFilter;
    const currentMembership = includeMaxResults ? searchMembershipFilter : membershipFilter;
    const setCurrentMembership = includeMaxResults ? setSearchMembershipFilter : setMembershipFilter;
    const hasActive = includeMaxResults ? activeSearchFilterCount > 0 : activeResultFilterCount > 0;

    return (
      <div className={className}>
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-400">
          {includeMaxResults ? "Điều kiện quét" : "Lọc kết quả"}
        </span>
        {includeMaxResults && (
          <div className="min-w-[140px] flex-1 sm:flex-none">
            <CustomSelect
              value={String(maxResults)}
              onChange={(val) => setMaxResults(String(val))}
              options={[10, 20, 30, 50, 100, 150, 200].map((value) => ({
                value: String(value),
                label: `Tối đa ${value} nhóm`,
              }))}
              size="sm"
              buttonClassName="h-7 border-slate-200 bg-white px-2 py-0 text-xs"
            />
          </div>
        )}
        <div className="w-[190px] min-w-[190px] flex-none">
          <CustomSelect
            value={currentMember}
            onChange={setCurrentMember}
            options={[
              { value: "all", label: "Mọi quy mô" },
              { value: "10k", label: "Trên 10.000 thành viên" },
              { value: "50k", label: "Trên 50.000 thành viên" },
              { value: "100k", label: "Trên 100.000 thành viên" },
            ]}
            size="sm"
            buttonClassName="h-7 border-slate-200 bg-white px-2 py-0 text-[11px]"
          />
        </div>
        <div className="min-w-[135px] flex-1 sm:flex-none">
          <CustomSelect
            value={currentFrequency}
            onChange={setCurrentFrequency}
            options={[
              { value: "all", label: "Mọi tần suất" },
              { value: "5", label: "Từ 5 bài mỗi ngày" },
              { value: "10", label: "Từ 10 bài mỗi ngày" },
              { value: "20", label: "Từ 20 bài mỗi ngày" },
            ]}
            size="sm"
            buttonClassName="h-7 border-slate-200 bg-white px-2 py-0 text-[11px]"
          />
        </div>
        <div className="min-w-[125px] flex-1 sm:flex-none">
          <CustomSelect
            value={currentGroupType}
            onChange={setCurrentGroupType}
            options={[
              { value: "all", label: "Mọi loại nhóm" },
              { value: "public", label: "Nhóm công khai" },
              { value: "private", label: "Nhóm riêng tư (kiểm duyệt)" },
            ]}
            size="sm"
            buttonClassName="h-7 border-slate-200 bg-white px-2 py-0 text-[11px]"
          />
        </div>
        <div className="min-w-[135px] flex-1 sm:flex-none">
          <CustomSelect
            value={currentMembership}
            onChange={setCurrentMembership}
            options={[
              { value: "all", label: "Mọi trạng thái tham gia" },
              { value: "joined", label: "Đã tham gia" },
              { value: "not_joined", label: "Chưa tham gia" },
            ]}
            size="sm"
            buttonClassName="h-7 border-slate-200 bg-white px-2 py-0 text-[11px]"
          />
        </div>
        {hasActive && (
          <button
            type="button"
            onClick={() => {
              if (includeMaxResults) setMaxResults("10");
              if (!includeMaxResults && setGroupFilter) setGroupFilter("");
              setCurrentMember("all");
              setCurrentGroupType("all");
              setCurrentFrequency("all");
              setCurrentMembership("all");
            }}
            className="inline-flex h-7 items-center gap-1 px-1 text-[10px] font-medium text-slate-500 hover:text-red-600"
          >
            <RotateCw className="size-3" /> Đặt lại
          </button>
        )}
      </div>
    );
  };

  return (
    <SectionCard
      number={stepNumber}
      title="Chọn nguồn nhóm Facebook"
      description="Tìm nhóm trực tiếp trên Facebook theo từ khóa, tải lên từ tệp danh sách hoặc dán sẵn đường dẫn nhóm."
      className="relative z-20 !overflow-visible"
      aside={
        <span className="shrink-0 whitespace-nowrap rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-primary">
          {selectedGroupKeys.length}/{baseGroups.length} đã chọn
        </span>
      }
    >
      <fieldset
        disabled={isLocked}
        className={`min-w-0 ${isLocked ? "pointer-events-none opacity-70" : ""}`}
      >
        <div className="flex w-full flex-wrap gap-1 rounded-lg bg-slate-100 p-1 sm:inline-flex sm:w-auto" role="group" aria-label="Nguồn danh sách nhóm">
          <button
            type="button"
            disabled={isFileProcessing}
            aria-pressed={groupSource === "search"}
            onClick={() => setGroupSource("search")}
            className={`flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-2 text-xs font-semibold transition-colors sm:flex-none sm:px-4 sm:text-sm ${groupSource === "search"
              ? "bg-white text-primary shadow-xs"
              : "text-slate-500 hover:text-slate-800"
              }`}
          >
            <Search size={16} /> Tìm theo từ khóa
          </button>
          <button
            type="button"
            disabled={isFileProcessing}
            aria-pressed={groupSource === "file"}
            onClick={() => setGroupSource("file")}
            className={`flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-2 text-xs font-semibold transition-colors sm:flex-none sm:px-4 sm:text-sm ${groupSource === "file"
              ? "bg-white text-primary shadow-xs"
              : "text-slate-500 hover:text-slate-800"
              }`}
          >
            <FileUp size={16} /> Nhập từ tệp
          </button>
          <button
            type="button"
            disabled={isFileProcessing}
            aria-pressed={groupSource === "paste"}
            onClick={() => setGroupSource("paste")}
            className={`flex flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-2 py-2 text-xs font-semibold transition-colors sm:flex-none sm:px-4 sm:text-sm ${groupSource === "paste"
              ? "bg-white text-primary shadow-xs"
              : "text-slate-500 hover:text-slate-800"
              }`}
          >
            <ClipboardPaste size={16} /> Dán đường dẫn
          </button>
        </div>

        {groupSource === "paste" && (
          <div className="mt-3">
            <textarea
              id="module7-group-links"
              aria-label="Danh sách đường dẫn nhóm, mỗi đường dẫn một dòng"
              value={pastedLinks}
              onChange={(event) => setPastedLinks(event.target.value)}
              placeholder={"https://www.facebook.com/groups/123456789\nhttps://www.facebook.com/groups/ten-nhom"}
              rows={5}
              className="block w-full resize-y rounded-lg border border-slate-200 p-3 text-sm outline-none focus:border-primary"
            />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              {groupFile ? (
                <p className="text-xs text-slate-600">
                  <span className="font-semibold text-emerald-600">{groupFile.validGroupsCount ?? 0} nhóm hợp lệ</span>
                  {" · "}
                  <span className="font-medium text-rose-600">{groupFile.invalidCount ?? 0} không hợp lệ</span>
                  {(groupFile.dedupCount ?? 0) > 0 && (
                    <>
                      {" · "}
                      <span className="text-slate-500">{groupFile.dedupCount} trùng lặp</span>
                    </>
                  )}
                </p>
              ) : (
                <span />
              )}
              <Button type="button" size="sm" disabled={isFileProcessing || !pastedLinks.trim()} onClick={() => processGroupLinks(pastedLinks, "Danh sách đường dẫn đã dán", pastedLinks.length)}>
                {isFileProcessing ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <Search className="mr-1.5 size-3.5" />}
                Kiểm tra danh sách
              </Button>
            </div>
          </div>
        )}

        {importProgress && (
          <p role="status" className="mt-2 text-xs font-medium text-primary">
            Đang quét nhóm: lô {importProgress.completed}/{importProgress.total} đã hoàn tất
          </p>
        )}

        {groupSource === "file" && (
          <div className="mt-3">
            <input
              ref={groupFileInputRef}
              type="file"
              accept=".txt,.csv,.xlsx"
              className="hidden"
              onChange={(event) => { handleGroupFileChange(event); event.target.value = ""; }}
            />
            <div
              onDragOver={(event) => event.preventDefault()}
              onDrop={handleGroupFileDrop}
              className={`rounded-lg border border-dashed p-3 transition-colors ${isFileProcessing
                ? "border-primary/40 bg-blue-50/50"
                : "border-slate-300 bg-slate-50/50 hover:border-primary/40"
                }`}
            >
              {isFileProcessing ? (
                <div className="flex items-center justify-center gap-2 py-3 text-xs font-medium text-primary">
                  <Loader2 className="size-4 animate-spin" /> Đang quét thông tin nhóm từ Facebook theo từng lô...
                </div>
              ) : groupFile ? (
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-emerald-50 text-emerald-600">
                      <FileText className="size-4" />
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="truncate text-xs font-semibold text-slate-800">{groupFile.name}</p>
                        <span className="text-[10px] font-semibold text-emerald-600">
                          {groupFile.validGroupsCount ?? 0} nhóm hợp lệ
                        </span>
                      </div>
                      <p className="mt-0.5 text-[10px] text-slate-400">
                        Đã bỏ {groupFile.dedupCount ?? 0} trùng lặp và {groupFile.invalidCount ?? 0} đường dẫn lỗi
                      </p>
                      {(groupFile.unverifiedCount ?? 0) > 0 && (
                        <p className="mt-0.5 text-[10px] text-amber-600">
                          {groupFile.unverifiedCount} nhóm chưa xác minh được thông tin Facebook
                        </p>
                      )}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => groupFileInputRef.current?.click()}
                      className="h-7 px-2.5 text-[11px]"
                    >
                      <RotateCw className="mr-1 size-3" /> Đổi tệp
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={handleRemoveGroupFile}
                      className="h-7 px-2 text-[11px] text-slate-500 hover:text-red-600"
                    >
                      <Trash2 className="mr-1 size-3" /> Xóa
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="flex items-center gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-blue-50 text-primary">
                      <FileUp size={16} />
                    </span>
                    <div>
                      <p className="text-base font-medium text-slate-700">Kéo thả tệp danh sách nhóm vào đây</p>
                      <p className="mt-0.5 text-xs text-slate-400">Hỗ trợ tệp văn bản, bảng tính ngăn cách bằng dấu phẩy và bảng tính Excel</p>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-4">
                    <button
                      type="button"
                      onClick={handleDownloadTemplate}
                      className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-primary"
                    >
                      <Download size={16} /> Tệp mẫu
                    </button>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => groupFileInputRef.current?.click()}
                      className="h-8 px-4 text-sm "
                    >
                      Chọn tệp
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {groupSource === "search" && (
          <div className="mt-3 rounded-lg border border-slate-200 p-3">
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
                <Input
                  value={groupSearch}
                  onChange={(event) => setGroupSearch(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      if (!isSearching) handleSearchGroups();
                    }
                  }}
                  placeholder="Nhập từ khóa, ví dụ: việc làm online"
                  className="h-9 pl-9 text-sm"
                />
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setShowSearchFilters((current) => !current)}
                className={`h-9 shrink-0 px-3 text-sm ${showSearchFilters || activeSearchFilterCount > 0
                  ? "border-primary/40 bg-blue-50 text-primary"
                  : ""
                  }`}
              >
                <ListFilter className="mr-2" size={16} /> Bộ lọc
                {activeSearchFilterCount > 0 && (
                  <span className="ml-1 rounded-full bg-primary px-1.5 py-0.5 text-sm leading-none text-white">
                    {activeSearchFilterCount}
                  </span>
                )}
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={isSearching}
                onClick={handleSearchGroups}
                className="h-9 shrink-0 px-4 text-sm"
              >
                {isSearching ? (
                  <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                ) : (
                  <Search className="mr-1.5 size-3.5" />
                )}
                {isSearching ? "Đang Quét..." : "Quét Nhóm"}
              </Button>
            </div>

            {(showSearchFilters || activeSearchFilterCount > 0) &&
              renderGroupFilters(
                "mt-2 flex flex-wrap items-center gap-2 rounded-md border border-slate-200 bg-slate-50/60 px-2.5 py-2",
                true
              )}

          </div>
        )}

        {shouldShowGroupTable && (
          <div className="mt-3 space-y-2">
            {baseGroups.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
                  <Input
                    value={groupFilter}
                    onChange={(event) => setGroupFilter?.(event.target.value)}
                    placeholder="Lọc nhanh theo tên hoặc đường dẫn..."
                    aria-label="Lọc nhanh danh sách nhóm"
                    className="h-8 pl-8 pr-7 text-xs"
                  />
                  {groupFilter.trim() && (
                    <button
                      type="button"
                      onClick={() => setGroupFilter?.("")}
                      title="Xóa từ khóa lọc"
                      aria-label="Xóa từ khóa lọc"
                      className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-slate-400 hover:text-slate-700"
                    >
                      <X className="size-3.5" />
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-slate-500">
                    Hiển thị <span className="font-semibold text-slate-700">{filteredGroups.length}</span>/{baseGroups.length} nhóm
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => setShowResultFilters((current) => !current)}
                    className={`h-8 px-2.5 text-xs ${showResultFilters || activeResultFilterCount > 0
                      ? "border-primary/40 bg-blue-50 text-primary"
                      : ""
                      }`}
                  >
                    <ListFilter className="mr-1.5 size-3.5" /> Lọc kết quả
                    {activeResultFilterCount > 0 && (
                      <span className="ml-1 rounded-full bg-primary px-1.5 py-0.5 text-[10px] leading-none text-white">
                        {activeResultFilterCount}
                      </span>
                    )}
                  </Button>
                </div>
              </div>
            )}

            {(showResultFilters || activeResultFilterCount > 0) &&
              renderGroupFilters(
                "flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2"
              )}

            <div ref={tableContainerRef} className="max-h-[340px] overflow-auto">
              {groupSource !== "search" ? (
                <Table className="min-w-[980px]">
                  <TableHeader className="sticky top-0 z-10">
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="w-10 px-3">
                        <Checkbox
                          checked={
                            filteredGroups.length > 0 &&
                            filteredGroups.every((group) => selectedGroupKeys.includes(group.key))
                          }
                          onCheckedChange={(checked) =>
                            setSelectedGroupKeys(checked ? filteredGroups.map((group) => group.key) : [])
                          }
                        />
                      </TableHead>
                      <TableHead className="w-16 px-2">#</TableHead>
                      <TableHead className="px-3">Nhóm Facebook</TableHead>
                      <TableHead className="w-28 px-3">Loại</TableHead>
                      <TableHead className="w-32 px-3">Hoạt động</TableHead>
                      <TableHead className="w-28 px-3">Thành viên</TableHead>
                      <TableHead className="w-36 px-3">Trạng thái</TableHead>
                      <TableHead className="w-14 px-2 text-center" />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {isFileProcessing ? (
                      <TableRow>
                        <TableCell colSpan={8} className="py-10 text-center text-slate-500">
                          <Loader2 className="mx-auto mb-2 animate-spin text-primary" size={20} />
                          <p className="text-sm">Đang kiểm tra đường dẫn và lấy tên, loại nhóm, hoạt động, số thành viên...</p>
                        </TableCell>
                      </TableRow>
                    ) : filteredGroups.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={8} className="py-10 text-center">
                          <div className="mx-auto mb-2 flex size-8 items-center justify-center rounded-full bg-slate-100 text-slate-400">
                            <AlertCircle className="size-4" />
                          </div>
                          <p className="text-xs font-medium text-slate-500">Danh sách chưa có nhóm hợp lệ</p>
                        </TableCell>
                      </TableRow>
                    ) : (
                      filteredGroups.map((group, idx) => {
                        const isSelected = selectedGroupKeys.includes(group.key);
                        const groupUrl = group.url || "";
                        const privacy = String(group.privacy || "unknown").trim().toLowerCase();
                        const isPublic = ["public", "công khai"].includes(privacy);
                        const isPrivate = ["private", "closed", "rieng tu", "riêng tư"].includes(privacy);
                        return (
                          <TableRow
                            key={group.key}
                            data-group-key={group.key}
                            data-state={isSelected ? "selected" : undefined}
                            onClick={(e) => handleRowClick(group.key, e)}
                            className="cursor-pointer select-none"
                          >
                            <TableCell className="px-3 py-2.5">
                              <Checkbox
                                checked={isSelected}
                                onCheckedChange={(checked) => toggleGroup(group.key, checked)}
                              />
                            </TableCell>
                            <TableCell className="px-2 py-2.5 font-mono text-sm text-slate-500">
                              {idx + 1}
                            </TableCell>
                            <TableCell className="px-3 py-2.5 whitespace-normal">
                              <div className="min-w-0">
                                <p className="truncate text-sm font-semibold text-slate-800">
                                  {group.name || group.uid || "Nhóm Facebook"}
                                </p>
                                {groupUrl && (
                                  <a
                                    href={groupUrl.startsWith("http") ? groupUrl : `https://${groupUrl}`}
                                    target="_blank"
                                    rel="noreferrer"
                                    onClick={(e) => e.stopPropagation()}
                                    className="mt-0.5 flex max-w-md items-center gap-1 truncate font-mono text-xs text-slate-400 hover:text-primary"
                                  >
                                    <span className="truncate">{groupUrl}</span>
                                    <ExternalLink className="size-2.5 shrink-0" />
                                  </a>
                                )}
                              </div>
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2.5">
                              <span className={`inline-flex items-center gap-1 text-sm ${isPublic ? "text-emerald-600" : isPrivate ? "text-amber-600" : "text-slate-500"}`}>
                                {isPublic ? <Globe size={15} /> : isPrivate ? <Lock size={15} /> : <AlertCircle size={15} />}
                                {isPublic ? "Công khai" : isPrivate ? "Riêng tư" : "Chưa rõ"}
                              </span>
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2.5 text-slate-500">{group.frequency || "—"}</TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2.5 font-medium text-slate-600">{group.members || "—"}</TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2.5">
                              {group.verified ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700"><Check className="size-3.5" /> Đã lấy thông tin</span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-700"><AlertCircle className="size-3.5" /> Chưa xác minh</span>
                              )}
                            </TableCell>
                            <TableCell className="px-2 py-2.5 text-center">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleRemoveSingleGroup(group.key);
                                }}
                                className="rounded p-1 text-slate-300 hover:bg-red-50 hover:text-red-500"
                                title="Xóa nhóm này"
                              >
                                <Trash2 size={16} />
                              </button>
                            </TableCell>
                          </TableRow>
                        );
                      })
                    )}
                  </TableBody>
                </Table>
              ) : (
                <Table className="min-w-[700px] text-left text-sm">
                  <TableHeader className="sticky top-0 z-10 bg-white text-slate-500 shadow-xs">
                    <TableRow className="border-b border-slate-200 hover:bg-transparent">
                      <TableHead className="w-10 px-3 py-2">
                        <Checkbox
                          checked={
                            filteredGroups.length > 0 &&
                            filteredGroups.every((group) => selectedGroupKeys.includes(group.key))
                          }
                          onCheckedChange={(checked) =>
                            setSelectedGroupKeys(checked ? filteredGroups.map((group) => group.key) : [])
                          }
                        />
                      </TableHead>
                      <TableHead className="px-2 py-2 font-semibold">Nhóm Facebook</TableHead>
                      <TableHead className="w-28 px-3 py-2 font-semibold">Loại</TableHead>
                      <TableHead className="w-32 px-3 py-2 font-semibold">Hoạt động</TableHead>
                      <TableHead className="w-28 px-3 py-2 font-semibold">Thành viên</TableHead>
                      <TableHead className="w-28 px-3 py-2 font-semibold">Tham gia</TableHead>
                      <TableHead className="w-12 px-2 py-2" />
                    </TableRow>
                  </TableHeader>
                  <TableBody className="divide-y divide-slate-100">
                    {isSearching ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-10 text-center text-slate-500">
                          <Loader2 className="mx-auto mb-2 animate-spin text-primary" size={20} />
                          <p className="text-sm">Đang quét nhóm Facebook...</p>
                        </TableCell>
                      </TableRow>
                    ) : filteredGroups.length === 0 ? (
                      <TableRow>
                        <TableCell colSpan={7} className="py-10 text-center">
                          <div className="mx-auto mb-2 flex size-8 items-center justify-center rounded-full bg-slate-100 text-slate-400">
                            <AlertCircle className="size-4" />
                          </div>
                          <p className="text-xs font-medium text-slate-500">Không có nhóm phù hợp</p>
                        </TableCell>
                      </TableRow>
                    ) : (
                      filteredGroups.map((group, idx) => {
                        const isSelected = selectedGroupKeys.includes(group.key);
                        const privacy = String(group.privacy || "unknown").trim().toLowerCase();
                        const isPublic = ["public", "công khai", "cong khai"].includes(privacy);
                        const isPrivate = ["private", "closed", "riêng tư", "rieng tu", "kiểm duyệt", "kiem duyet"].includes(privacy);
                        const membership = String(group.membership_status || "unknown").trim().toLowerCase();
                        const isJoined = ["joined", "member", "đã tham gia", "da tham gia"].includes(membership);
                        const isNotJoined = ["not_joined", "not joined", "not a member", "chưa tham gia", "chua tham gia"].includes(membership);
                        const groupUrl = group.url || "";
                        return (
                          <TableRow
                            key={group.key}
                            data-group-key={group.key}
                            data-state={isSelected ? "selected" : undefined}
                            onClick={(e) => handleRowClick(group.key, e)}
                            className="cursor-pointer select-none"
                          >
                            <TableCell className="px-3 py-2">
                              <Checkbox
                                checked={isSelected}
                                onCheckedChange={(checked) => toggleGroup(group.key, checked)}
                              />
                            </TableCell>
                            <TableCell className="px-2 py-2 whitespace-normal">
                              <div className="flex items-center gap-2">
                                <span className="w-5 shrink-0 text-right font-mono text-sm text-slate-500">
                                  {idx + 1}
                                </span>
                                <div className="min-w-0">
                                  <div className="flex items-center gap-1.5">
                                    <p className="truncate font-semibold text-slate-800">{group.name || "Nhóm chưa có tên"}</p>
                                    {group.already_posted && (
                                      <span className="shrink-0 rounded bg-rose-50 px-1.5 py-0.5 text-[9px] text-rose-600">Đã đăng</span>
                                    )}
                                  </div>
                                  {groupUrl && (
                                    <a
                                      href={groupUrl.startsWith("http") ? groupUrl : `https://${groupUrl}`}
                                      target="_blank"
                                      rel="noreferrer"
                                      onClick={(e) => e.stopPropagation()}
                                      className="mt-0.5 flex max-w-md items-center gap-1 truncate font-mono text-xs text-slate-400 hover:text-primary"
                                    >
                                      <span className="truncate">{groupUrl}</span>
                                      <ExternalLink className="size-2.5 shrink-0" />
                                    </a>
                                  )}
                                </div>
                              </div>
                            </TableCell>
                            <TableCell className="px-3 py-2">
                              <span className={`inline-flex items-center gap-1 text-sm ${isPublic ? "text-emerald-600" : isPrivate ? "text-amber-600" : "text-slate-500"}`}>
                                {isPublic ? <Globe size={16} /> : isPrivate ? <Lock size={16} /> : <AlertCircle size={16} />}
                                {isPublic ? "Công khai" : isPrivate ? "Riêng tư" : "Chưa rõ"}
                              </span>
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2 text-slate-500">{group.frequency || "—"}</TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2 font-medium text-slate-600">{group.members || "—"}</TableCell>
                            <TableCell className="whitespace-nowrap px-3 py-2 text-xs">
                              {isJoined ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                                  Đã tham gia
                                </span>
                              ) : isNotJoined ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-600">
                                  Chưa tham gia
                                </span>
                              ) : (
                                <span className="text-slate-400">—</span>
                              )}
                            </TableCell>
                            <TableCell className="px-2 py-2 text-center">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handleRemoveSingleGroup(group.key);
                                }}
                                className="rounded p-1 text-slate-300 hover:bg-red-50 hover:text-red-500"
                                title="Xóa nhóm này"
                              >
                                <Trash2 size={16} />
                              </button>
                            </TableCell>
                          </TableRow>
                        );
                      })
                    )}
                  </TableBody>
                </Table>
              )}
            </div>
            {filteredGroups.length > 0 && (
              <div className="px-1 text-right text-xs text-slate-600">
                Có thể giữ và kéo chuột để chọn nhiều nhóm.
              </div>
            )}
          </div>
        )}

      </fieldset>

    </SectionCard>
  );
}
