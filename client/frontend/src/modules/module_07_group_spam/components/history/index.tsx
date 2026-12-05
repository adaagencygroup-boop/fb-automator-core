"use client";
import React, { useState, useCallback } from "react";
import { Download } from "lucide-react";
import { toast } from "@/lib/toast";
import { PageHeader } from "../common";
import {
  useDebouncedSearch,
  useGroupHistory,
  useGroupHistoryCampaignOptions,
  useOpenGroupHistoryRecord,
} from "../../queries/queries";
import { useCommentHistory } from "../../queries/comment.queries";
import QueryFeedback from "../QueryFeedback";
import HistoryStatsSection from "./HistoryStatsSection";
import HistoryFilterSection from "./HistoryFilterSection";
import HistoryTableSection, {
  taskStatusLabel,
} from "./HistoryTableSection";
import HistoryDetailDialog from "./HistoryDetailDialog";
export default function GroupHistoryModule() {
  const [searchTerm, setSearchTerm] = useState("");
  const [campaignFilter, setCampaignFilter] = useState("ALL");
  const [seedingType, setSeedingType] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [timeRange, setTimeRange] = useState("all");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const dateError =
    timeRange === "custom" && startDate && endDate && startDate > endDate
      ? "Khoảng ngày không hợp lệ: Từ ngày không được lớn hơn Đến ngày."
      : "";
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [detailItem, setDetailItem] = useState(null);
  const [openingRecordId, setOpeningRecordId] = useState(null);
  const openRecordMutation = useOpenGroupHistoryRecord();
  const resolveDateParams = useCallback(() => {
    const now = new Date();
    if (timeRange === "today") {
      const today = now.toISOString().slice(0, 10);
      return { from_date: today, to_date: today };
    }
    if (timeRange === "7days") {
      const d = new Date();
      d.setDate(d.getDate() - 7);
      return {
        from_date: d.toISOString().slice(0, 10),
        to_date: now.toISOString().slice(0, 10),
      };
    }
    if (timeRange === "30days") {
      const d = new Date();
      d.setDate(d.getDate() - 30);
      return {
        from_date: d.toISOString().slice(0, 10),
        to_date: now.toISOString().slice(0, 10),
      };
    }
    if (timeRange === "custom") {
      return {
        from_date: startDate.trim() || undefined,
        to_date: endDate.trim() || undefined,
      };
    }
    return { from_date: undefined, to_date: undefined };
  }, [timeRange, startDate, endDate]);
  const [debouncedSearch, flushSearch] = useDebouncedSearch(searchTerm);
  const params = {
    q: debouncedSearch || undefined,
    campaign_id: campaignFilter !== "ALL" ? campaignFilter : undefined,
    action_type: seedingType,
    status: statusFilter,
    ...resolveDateParams(),
    page: currentPage,
    page_size: pageSize,
    include_campaigns: false,
  };
  const isCommentFilter = seedingType === "COMMENT";
  const generalHistoryQuery = useGroupHistory(
    params,
    !dateError && !isCommentFilter,
  );
  const commentHistoryQuery = useCommentHistory(
    params,
    !dateError && isCommentFilter,
  );
  const historyQuery = isCommentFilter
    ? commentHistoryQuery
    : generalHistoryQuery;
  const campaignOptionsQuery = useGroupHistoryCampaignOptions();
  const records = historyQuery.data?.records || [];
  const campaignsList =
    campaignOptionsQuery.data?.campaigns || historyQuery.data?.campaigns || [];
  const stats = historyQuery.data?.stats || {
    total: 0,
    success: 0,
    failed: 0,
    success_rate: "0%",
    failed_rate: "0%",
  };
  const totalPages = historyQuery.data?.pagination?.total_pages || 1;
  const loading = historyQuery.isLoading;
  const updateFilter = (setter) => (value) => {
    setter(value);
    setCurrentPage(1);
  };
  const handleFilter = (e) => {
    e?.preventDefault();
    if (dateError) return;
    flushSearch();
    if (currentPage === 1 && debouncedSearch === searchTerm.trim())
      historyQuery.refetch();
    else setCurrentPage(1);
  };
  const handleResetFilter = () => {
    setSearchTerm("");
    flushSearch("");
    setCampaignFilter("ALL");
    setSeedingType("ALL");
    setStatusFilter("ALL");
    setTimeRange("all");
    setStartDate("");
    setEndDate("");
    setCurrentPage(1);
  };
  const handleExportCSV = () => {
    if (!records.length) {
      toast.warning("Không có dữ liệu lịch sử để xuất tệp!", "THÔNG BÁO");
      return;
    }
    const headers = [
      "Số thứ tự,Thời gian,Loại,Chiến dịch,Mã tài khoản,Mã nhóm,Nhóm,Nội dung,Trạng thái,Kết quả,Đường dẫn liên quan",
    ];
    const rows = records.map(
      (item) =>
        `"${item.stt}","${item.time}","${item.action_type === "POST" ? "Đăng bài" : "Bình luận"}","${(item.campaign_name || "").replace(/"/g, '""')}","${item.account_uid}","${item.group_uid || ""}","${(item.group_name || "").replace(/"/g, '""')}","${(item.content || "").replace(/"/g, '""')}","${taskStatusLabel(item.status)}","${(item.result || "").replace(/"/g, '""')}","${item.result_url || ""}"`,
    );
    const csvContent = "\uFEFF" + [headers, ...rows].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `lich_su_nhom_facebook_${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    toast.success("Đã xuất tệp dữ liệu lịch sử thành công!", "XUẤT DỮ LIỆU");
  };
  const handleOpenResult = async (item) => {
    if (!item?.id || openingRecordId) return;
    const isComment =
      String(item.action_type || "").toUpperCase() === "COMMENT";
    const targetLabel = item.has_permalink
      ? isComment
        ? "bình luận"
        : "bài đăng"
      : "nhóm";
    setOpeningRecordId(item.id);
    try {
      const response = await openRecordMutation.mutateAsync(item.id);
      toast.success(
        response?.message ||
          `Đang mở ${targetLabel} bằng trình duyệt của tài khoản ${item.account_uid}`,
        "ĐANG MỞ TRÌNH DUYỆT",
      );
    } catch (error) {
      toast.error(
        error.message ||
          `Không thể mở ${targetLabel} bằng trình duyệt của tài khoản`,
        isComment ? "LỖI MỞ BÌNH LUẬN" : "LỖI MỞ BÀI ĐĂNG",
      );
    } finally {
      setOpeningRecordId(null);
    }
  };
  return (
    <div className="space-y-3">
      <PageHeader
        heading="Lịch sử đăng bài và bình luận nhóm"
        description="Tra cứu lịch sử đăng bài và bình luận trong các nhóm Facebook, theo dõi kết quả thực hiện và mở lại bài viết đã đăng."
        button={{
          label: "Xuất dữ liệu",
          icon: <Download className="mr-1.5 size-3.5" />,
          variant: "outline",
          disabled: !records.length,
          onClick: handleExportCSV,
          className:
            "border-slate-200 text-sm py-3 px-4 text-slate-700 hover:bg-slate-50",
        }}
      />
      <HistoryStatsSection stats={stats} />
      <HistoryFilterSection
        searchTerm={searchTerm}
        onSearchChange={updateFilter(setSearchTerm)}
        campaignFilter={campaignFilter}
        onCampaignChange={updateFilter(setCampaignFilter)}
        campaignsList={campaignsList}
        seedingType={seedingType}
        onSeedingTypeChange={updateFilter(setSeedingType)}
        statusFilter={statusFilter}
        onStatusChange={updateFilter(setStatusFilter)}
        timeRange={timeRange}
        onTimeRangeChange={updateFilter(setTimeRange)}
        startDate={startDate}
        onStartDateChange={updateFilter(setStartDate)}
        endDate={endDate}
        onEndDateChange={updateFilter(setEndDate)}
        dateError={dateError}
        onSubmit={handleFilter}
        onReset={handleResetFilter}
      />
      <QueryFeedback query={historyQuery} label="lịch sử" />
      <HistoryTableSection
        records={records}
        totalCount={stats.total}
        loading={loading}
        pageSize={pageSize}
        onPageSizeChange={(size) => {
          setPageSize(size);
          setCurrentPage(1);
        }}
        currentPage={currentPage}
        totalPages={totalPages}
        onPageChange={setCurrentPage}
        openingRecordId={openingRecordId}
        onOpenResult={handleOpenResult}
        onSelectDetail={setDetailItem}
      />
      <HistoryDetailDialog
        item={detailItem}
        openingRecordId={openingRecordId}
        onOpenResult={handleOpenResult}
        onClose={() => setDetailItem(null)}
      />
    </div>
  );
}
