"use client";

import React, { useState, useMemo, useEffect, useCallback } from "react";
import { useRouter } from "next/navigation";
import { Download } from "lucide-react";
import { toast } from "@/lib/toast";
import { PageHeader } from "../shared/components";
import {
  getGroupCampaignRerunConfig,
  getCurrentGroupCampaign,
  runGroupCampaign,
  pauseGroupCampaign,
  resumeGroupCampaign,
  stopGroupCampaign,
} from "../service";
import { useDebouncedSearch, useGroupCampaigns, useDeleteGroupCampaign, useInvalidateGroupResults } from "../shared/queries";
import QueryFeedback from "../shared/QueryFeedback";
import CampaignStatsSection from "./components/CampaignStatsSection";
import CampaignFilterSection from "./components/CampaignFilterSection";
import CampaignTableSection from "./components/CampaignTableSection";
import CampaignDeleteDialog from "./components/CampaignDeleteDialog";

const ITEMS_PER_PAGE = 10;

export default function GroupCampaignsModule() {
  const router = useRouter();

  const [activeJob, setActiveJob] = useState(null);
  const [busyCampaignId, setBusyCampaignId] = useState(null);
  const invalidateGroupResults = useInvalidateGroupResults();

  // Bộ lọc
  const [searchQuery, setSearchQuery] = useState("");
  const [timeFilter, setTimeFilter] = useState("all");
  const [customFromDate, setCustomFromDate] = useState("");
  const [customToDate, setCustomToDate] = useState("");
  const [actionTypeFilter, setActionTypeFilter] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");

  // Phân trang
  const [currentPage, setCurrentPage] = useState(1);

  // Modal Xóa chiến dịch (CAMP-04)
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [campaignToDelete, setCampaignToDelete] = useState(null);
  const deleteMutation = useDeleteGroupCampaign();
  const deleteLoading = deleteMutation.isPending;
  const [debouncedSearch, flushSearch] = useDebouncedSearch(searchQuery);
  const dateError = timeFilter === "custom" && customFromDate && customToDate && customFromDate > customToDate
    ? "Khoảng ngày không hợp lệ: Từ ngày không được lớn hơn Đến ngày."
    : "";
  const params = {
    q: debouncedSearch || undefined,
    time_filter: timeFilter,
    from_date: timeFilter === "custom" ? customFromDate || undefined : undefined,
    to_date: timeFilter === "custom" ? customToDate || undefined : undefined,
    action_type: actionTypeFilter,
    status: statusFilter,
  };
  const campaignQuery = useGroupCampaigns(params, !dateError);
  const campaigns = campaignQuery.data?.campaigns || [];
  const loading = campaignQuery.isLoading;
  const updateFilter = (setter) => (value) => {
    setter(value);
    setCurrentPage(1);
  };

  const refreshActiveJob = useCallback(async () => {
    try {
      const job = await getCurrentGroupCampaign();
      const status = String(job?.status || "").toUpperCase();
      setActiveJob(["QUEUED", "RUNNING", "PAUSED", "STOPPING", "SCHEDULED"].includes(status) ? job : null);
    } catch {
      // Keep the last known state when the brief status poll fails.
    }
  }, []);

  useEffect(() => {
    void refreshActiveJob();
    const timer = window.setInterval(() => void refreshActiveJob(), 2000);
    return () => window.clearInterval(timer);
  }, [refreshActiveJob]);

  const stats = useMemo(() => {
    const total = campaigns.length;
    const completed = campaigns.filter((c) => c.status === "COMPLETED").length;
    const totalInteractions = campaigns.reduce((acc, c) => acc + (c.total_interactions || 0), 0);
    const interactions = totalInteractions.toLocaleString("vi-VN");
    return { total, completed, interactions };
  }, [campaigns]);

  const totalPages = Math.max(1, Math.ceil(campaigns.length / ITEMS_PER_PAGE));
  const paginatedCampaigns = useMemo(() => {
    const start = (currentPage - 1) * ITEMS_PER_PAGE;
    return campaigns.slice(start, start + ITEMS_PER_PAGE);
  }, [campaigns, currentPage]);

  const handleFilter = (e) => {
    e?.preventDefault();
    if (dateError) {
      toast.error(dateError, "LỖI BỘ LỌC");
      return;
    }
    flushSearch();
    setCurrentPage(1);
    if (debouncedSearch === searchQuery.trim()) campaignQuery.refetch();
  };

  const handleResetFilter = () => {
    setSearchQuery("");
    flushSearch("");
    setTimeFilter("all");
    setCustomFromDate("");
    setCustomToDate("");
    setActionTypeFilter("ALL");
    setStatusFilter("ALL");
    setCurrentPage(1);
  };

  const handleExportData = () => {
    if (!campaigns.length) {
      toast.info("Không có dữ liệu chiến dịch để xuất", "THÔNG BÁO");
      return;
    }

    try {
      const headers = ["Mã chiến dịch", "Tên chiến dịch", "Loại", "Ngày chạy", "Tài khoản đã chạy", "Lần chạy", "Trạng thái"];
      const rows = campaigns.map((c, i) => [
        `CD${String(i + 1).padStart(3, "0")}`,
        `"${c.name?.replace(/"/g, '""') || ""}"`,
        c.action_type === "POST" ? "Đăng bài" : "Bình luận",
        c.last_run_at || c.created_at || "",
        c.total_accounts_run || 0,
        c.total_runs || 1,
        c.status || "",
      ]);

      const csvContent = "data:text/csv;charset=utf-8,\uFEFF" + [headers.join(","), ...rows.map((e) => e.join(","))].join("\n");
      const link = document.createElement("a");
      link.setAttribute("href", encodeURI(csvContent));
      link.setAttribute("download", `danh_sach_chien_dich_${new Date().toISOString().slice(0, 10)}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      toast.success("Đã xuất dữ liệu chiến dịch thành công!", "XUẤT DỮ LIỆU");
    } catch (err) {
      toast.error("Không thể xuất tệp dữ liệu: " + err.message, "LỖI");
    }
  };

  const handleEdit = async (campaign) => {
    try {
      toast.info(`Đang mở cấu hình chiến dịch "${campaign.name}"...`, "CHỈNH SỬA CHIẾN DỊCH");
      const rerunData = await getGroupCampaignRerunConfig(campaign.id);
      sessionStorage.setItem("fb_rerun_campaign", JSON.stringify(rerunData));

      if (String(campaign.action_type || "").toUpperCase() === "COMMENT") {
        router.push("/groups/comment");
      } else {
        router.push("/groups/post");
      }
    } catch (err) {
      toast.error(err.message || "Không thể mở cấu hình chiến dịch", "LỖI CHỈNH SỬA");
    }
  };

  const handleStart = async (campaign) => {
    setBusyCampaignId(campaign.id);
    try {
      const saved = await getGroupCampaignRerunConfig(campaign.id);
      const config = saved?.config || {};
      const settings = { ...(config.settings || {}), schedule_times: [] };
      delete settings.schedule_at;
      delete settings.schedule_date;
      const started = await runGroupCampaign({
        ...config,
        campaign_id: campaign.id,
        name: campaign.name,
        description: campaign.description || "",
        action_type: campaign.action_type,
        settings,
      });
      if (started?.job_id) setActiveJob(started);
      toast.success(`Đã bắt đầu chiến dịch "${campaign.name}".`, "CHIẾN DỊCH ĐANG CHẠY");
      await Promise.all([campaignQuery.refetch(), refreshActiveJob()]);
      invalidateGroupResults();
    } catch (err) {
      toast.error(err.message || "Không thể bắt đầu chiến dịch", "LỖI BẮT ĐẦU");
    } finally {
      setBusyCampaignId(null);
    }
  };

  const activeStatus = String(activeJob?.status || "").toUpperCase();
  const bulkCounts = {
    // The campaign service permits one active group campaign per account owner.
    start: !activeJob && campaigns.length > 0 ? 1 : 0,
    pause: activeStatus === "RUNNING" ? 1 : 0,
    resume: activeStatus === "PAUSED" ? 1 : 0,
    stop: ["QUEUED", "RUNNING", "PAUSED", "SCHEDULED"].includes(activeStatus) ? 1 : 0,
  };

  const handleBulkStart = (targetCampaigns = campaigns) => {
    if (activeJob || !targetCampaigns.length) return;
    void handleStart(targetCampaigns[0]);
  };

  const handleBulkPause = (targetCampaigns = campaigns) => {
    const campaign = targetCampaigns.find((item) => String(item.id) === String(activeJob?.campaign_id));
    if (campaign && activeJob) void handleTogglePause(campaign, activeJob);
  };

  const handleBulkResume = handleBulkPause;

  const handleBulkStop = (targetCampaigns = campaigns) => {
    const campaign = targetCampaigns.find((item) => String(item.id) === String(activeJob?.campaign_id));
    if (campaign && activeJob) void handleStop(campaign, activeJob);
  };

  const handleTogglePause = async (campaign, job) => {
    setBusyCampaignId(campaign.id);
    try {
      const updated = job.status === "PAUSED"
        ? await resumeGroupCampaign(job.job_id)
        : await pauseGroupCampaign(job.job_id);
      setActiveJob(updated);
      toast.success(updated.status === "PAUSED" ? "Chiến dịch đã tạm dừng." : "Chiến dịch đã tiếp tục chạy.", updated.status === "PAUSED" ? "ĐÃ TẠM DỪNG" : "ĐANG CHẠY");
    } catch (err) {
      toast.error(err.message || "Không thể cập nhật trạng thái chiến dịch", "LỖI CẬP NHẬT");
      void refreshActiveJob();
    } finally {
      setBusyCampaignId(null);
    }
  };

  const handleStop = async (campaign, job) => {
    setBusyCampaignId(campaign.id);
    try {
      const updated = await stopGroupCampaign(job.job_id);
      setActiveJob(updated);
      toast.info("Đã gửi yêu cầu dừng. Tác vụ hiện tại sẽ kết thúc trước khi chiến dịch dừng hẳn.", "ĐANG DỪNG CHIẾN DỊCH");
    } catch (err) {
      toast.error(err.message || "Không thể dừng chiến dịch", "LỖI DỪNG");
    } finally {
      setBusyCampaignId(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!campaignToDelete) return;
    try {
      await deleteMutation.mutateAsync(campaignToDelete.id);
      toast.success(`Đã xóa vĩnh viễn chiến dịch "${campaignToDelete.name}" thành công!`, "ĐÃ XÓA");
      setDeleteModalOpen(false);
      setCampaignToDelete(null);
      setCurrentPage(1);
    } catch (err) {
      toast.error(err.message || "Không thể xóa chiến dịch", "LỖI");
    }
  };

  const handleViewCampaign = (campaign) => {
    if (!campaign?.id) return;
    sessionStorage.setItem("module07-campaign-list-return", JSON.stringify({ campaignId: String(campaign.id), savedAt: Date.now() }));
    router.push(`/groups/campaigns/detail/?id=${encodeURIComponent(campaign.id)}`);
  };

  return (
    <div className="space-y-3">
      <PageHeader
        heading="Quản lý chiến dịch nhóm Facebook"
        desc="Theo dõi chiến dịch đang chạy, bắt đầu lại, tạm dừng, dừng hẳn hoặc chỉnh sửa cấu hình cho lượt chạy tiếp theo."
        button={{
          label: "Xuất dữ liệu",
          icon: <Download className="size-3.5 text-slate-500" />,
          variant: "outline",
          onClick: handleExportData,
          className: "h-9 gap-2 border-slate-200 text-xs font-medium text-slate-700 shadow-2xs hover:bg-slate-50",
        }}
      />

      <CampaignStatsSection stats={stats} />

      <CampaignFilterSection
        searchQuery={searchQuery}
        setSearchQuery={updateFilter(setSearchQuery)}
        timeFilter={timeFilter}
        setTimeFilter={updateFilter(setTimeFilter)}
        actionTypeFilter={actionTypeFilter}
        setActionTypeFilter={updateFilter(setActionTypeFilter)}
        statusFilter={statusFilter}
        setStatusFilter={updateFilter(setStatusFilter)}
        customFromDate={customFromDate}
        setCustomFromDate={updateFilter(setCustomFromDate)}
        customToDate={customToDate}
        setCustomToDate={updateFilter(setCustomToDate)}
        onReset={handleResetFilter}
        onSubmit={handleFilter}
      />

      {dateError && <p role="alert" className="text-sm text-rose-600">{dateError}</p>}
      <QueryFeedback query={campaignQuery} label="danh sách chiến dịch" />

      <CampaignTableSection
        campaigns={campaigns}
        paginatedCampaigns={paginatedCampaigns}
        loading={loading}
        currentPage={currentPage}
        totalPages={totalPages}
        itemsPerPage={ITEMS_PER_PAGE}
        onPageChange={setCurrentPage}
        onView={handleViewCampaign}
        onStart={handleStart}
        onTogglePause={handleTogglePause}
        onStop={handleStop}
        onEdit={handleEdit}
        onDelete={(camp) => {
          setCampaignToDelete(camp);
          setDeleteModalOpen(true);
        }}
        activeJob={activeJob}
        busyCampaignId={busyCampaignId}
        bulkCounts={bulkCounts}
        onBulkStart={handleBulkStart}
        onBulkPause={handleBulkPause}
        onBulkResume={handleBulkResume}
        onBulkStop={handleBulkStop}
      />

      <CampaignDeleteDialog
        open={deleteModalOpen}
        onOpenChange={setDeleteModalOpen}
        campaign={campaignToDelete}
        loading={deleteLoading}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
