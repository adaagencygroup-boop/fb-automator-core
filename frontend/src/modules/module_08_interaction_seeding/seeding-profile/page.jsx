"use client";

import { seedingApi, SEEDING_TYPE_LABELS } from "@/modules/module_08_interaction_seeding/service";
import { normalizeTargetUrl } from "@/modules/module_08_interaction_seeding/validation";
import { useLocalSSE } from "@/modules/module_02_account_manager/hooks/useLocalSSE.js";
import { toast } from "@/components/ui/toast";
import { UserCheck } from "lucide-react";
import { useEffect, useState } from "react";
import ProfileAccountConfig from "./_components/ProfileAccountConfig";
import ProfileActionBar from "./_components/ProfileActionBar";
import ProfileProgressTerminal from "./_components/ProfileProgressTerminal";
import ProfileSummaryCards from "./_components/ProfileSummaryCards";
import ProfileTargetSection from "./_components/ProfileTargetSection";
import AccountSelectModal from "../_components/AccountSelectModal";
import { loadSavedUids, resolveInitialUids, saveSelectedUids } from "../accountSelection.mjs";

export default function SeedingProfilePage() {
  const [targets, setTargets] = useState([]);
  const [successMessage, setSuccessMessage] = useState(null);
  const [accountCount, setAccountCount] = useState(2);
  const [chromeThreads, setChromeThreads] = useState(2);
  const [selectedUids, setSelectedUids] = useState([]);
  const [isAccountModalOpen, setIsAccountModalOpen] = useState(false);
  const [delayMin, setDelayMin] = useState(30);
  const [delayMax, setDelayMax] = useState(60);
  const [isRunning, setIsRunning] = useState(false);
  const [isStopping, setIsStopping] = useState(false);
  const [currentCampaignId, setCurrentCampaignId] = useState(null);

  // Real accounts count from backend database
  const [liveAccountsCount, setLiveAccountsCount] = useState(0);
  const [totalAccountsCount, setTotalAccountsCount] = useState(0);

  useEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    seedingApi
      .getAccounts()
      .then((accs) => {
        if (Array.isArray(accs)) {
          setTotalAccountsCount(accs.length);
          // Tài khoản khả dụng: BẮT BUỘC có trạng thái live và đã đăng nhập (logged_in)
          const validLiveLoggedIn = accs.filter(
            (a) =>
              a.status?.toLowerCase() === "live" &&
              a.login_status?.toLowerCase() === "logged_in",
          );
          const validCount = validLiveLoggedIn.length;
          setLiveAccountsCount(validCount);
          setChromeThreads((current) => Math.min(current, Math.max(1, Math.min(20, validCount))));
          // Giữ đúng tài khoản đã chọn lần trước (bỏ tài khoản không còn khả dụng)
          const { uids: initialUids, restored, dropped } = resolveInitialUids(
            validLiveLoggedIn.map((a) => a.uid),
            loadSavedUids("PROFILE"),
          );
          setSelectedUids(initialUids);
          setAccountCount(initialUids.length);
          if (restored && dropped > 0) {
            if (initialUids.length === 0) {
              toast.warning(
                "Các tài khoản đã chọn lần trước không còn khả dụng (Die / đăng xuất / đã xóa). Vui lòng chọn lại tài khoản.",
                "CHƯA CHỌN TÀI KHOẢN",
              );
            } else {
              addLog(`${dropped} tài khoản đã chọn lần trước không còn khả dụng — đã bỏ chọn.`, "warn");
            }
          }
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const maxThreads = Math.min(20, liveAccountsCount, accountCount);
    if (maxThreads > 0) setChromeThreads((current) => Math.min(current, maxThreads));
  }, [liveAccountsCount, accountCount]);

  // Realtime logs: local UI notifications + SSE backend stream
  const { logs: sseLogs, clearLogs: clearSseLogs } = useLocalSSE(true);
  const [localLogs, setLocalLogs] = useState([]);
  const clearProgressLogs = () => {
    setLocalLogs([]);
    clearSseLogs();
  };

  const addLog = (text, type = "info") => {
    const time = new Date().toLocaleTimeString("vi-VN");
    setLocalLogs((prev) => [
      ...prev,
      { id: Math.random().toString(), text, time, type },
    ]);
  };

  // Merge SSE logs with local UI logs
  const combinedLogs = [
    ...localLogs,
    ...sseLogs.map((l, idx) => {
      let displayTime = l.timestamp || l.time;
      if (displayTime && displayTime.length > 10) {
        try {
          displayTime = new Date(displayTime).toLocaleTimeString("vi-VN");
        } catch {}
      }
      return {
        id: `sse-${l.timestamp || l.time || idx}-${idx}`,
        text: l.message,
        time: displayTime || "--:--:--",
        type: l.type === "warning" ? "warn" : l.type || "info",
      };
    }),
  ];

  // Lô seeding đang chạy trên máy (mọi loại trang), kiểm tra khi mở trang và mỗi 3 giây. Mỗi lúc chỉ chạy 1 lô:
  // - Lô của trang này: khôi phục trạng thái đang chạy (ẩn nút Bắt đầu, hiện nút Dừng) khi chuyển trang rồi quay lại.
  // - Lô của trang khác (otherRunning): khoá nút Bắt đầu, nút Dừng dừng lô đó.
  const [otherRunning, setOtherRunning] = useState(null);
  useEffect(() => {
    let cancelled = false;
    const checkActive = () =>
      seedingApi
        .getActiveSeedingCampaign()
        .then((res) => {
          if (cancelled) return;
          if (res?.campaign_id && res.campaign_type === "PROFILE") {
            setOtherRunning(null);
            setCurrentCampaignId(res.campaign_id);
            setIsRunning(true);
          } else if (res?.campaign_id) {
            const typeLabel = SEEDING_TYPE_LABELS[res.campaign_type] || res.campaign_type;
            setOtherRunning({ id: res.campaign_id, label: `${typeLabel} #${res.campaign_id}` });
          } else {
            setOtherRunning(null);
          }
        })
        .catch(() => {});
    checkActive();
    const timer = setInterval(checkActive, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  // Poll campaign status while running
  useEffect(() => {
    if (!isRunning || !currentCampaignId) return;
    let cancelled = false;
    let inFlight = false;
    let lastSuccessCount = -1;
    const refreshTargets = async () => {
      const res = await seedingApi.getSeedingTargets("PROFILE", false, true);
      if (cancelled) return;
      const nextTargets = res?.targets || [];
      setTargets((current) =>
        current.length === nextTargets.length &&
        current.every((target, index) => target.id === nextTargets[index]?.id)
          ? current
          : nextTargets,
      );
    };
    const pollStatus = async () => {
      if (cancelled || inFlight) return;
      inFlight = true;
      try {
        const progress = await seedingApi.getBatchProgress(currentCampaignId);
        if (!cancelled && progress) {
          const status =
            progress.posts?.find((post) => post.campaign_id === currentCampaignId)?.status ||
            progress.posts?.[0]?.status;
          const isBatchActive = progress.running;
          const successCount = Number(progress.totals?.success || 0);
          const successChanged = successCount !== lastSuccessCount;
          if (successChanged) {
            lastSuccessCount = successCount;
            await refreshTargets();
          }
          if (
            !isBatchActive &&
            (status === "COMPLETED" ||
              status === "FAILED" ||
              status === "STOPPED")
          ) {
            setIsRunning(false);
            addLog(
              `Chiến dịch hoàn tất với trạng thái: ${status}.`,
              status === "COMPLETED" ? "success" : "warn",
            );
            if (!successChanged) await refreshTargets();
          }
        }
      } catch (err) {
        // Ignore polling error
      } finally {
        inFlight = false;
      }
    };
    pollStatus();
    const interval = setInterval(pollStatus, 2000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [isRunning, currentCampaignId]);

  // Load saved targets from database on mount
  useEffect(() => {
    seedingApi
      .getSeedingTargets("PROFILE")
      .then((res) => {
        setTargets(res?.targets || []);
        if (res && res.targets && res.targets.length > 0) {
          setSuccessMessage(
            `Đã tải ${res.targets.length} trang cá nhân từ cơ sở dữ liệu`,
          );
        }
      })
      .catch(() => {});
  }, []);

  const handleAddTargets = async (rawUrls) => {
    try {
      const normalizedUrls = (rawUrls || []).map((u) => normalizeTargetUrl(u, "PROFILE"));
      const res = await seedingApi.validateSeedingTargets("PROFILE", normalizedUrls);
      if (!Array.isArray(res?.targets) || !Number.isInteger(res.visible_submitted_count)) {
        throw new Error("Không nhận được kết quả xác nhận danh sách Trang cá nhân từ máy chủ.");
      }
      setTargets(res.targets);
      setSuccessMessage(res.targets.length ? `Danh sách có ${res.targets.length} Trang cá nhân` : null);
      return res.visible_submitted_count;
    } catch (e) {
      addLog(`Lỗi lưu link trang cá nhân: ${e.message}`, "error");
      throw e;
    }
  };

  const handleRemoveTarget = async (index) => {
    if (isRunning) {
      toast.warning("Không thể xóa Trang cá nhân khi đang chạy seeding!");
      return;
    }
    const targetToRemove = targets[index];
    if (targetToRemove) {
      try {
        await seedingApi.deleteSeedingTarget(targetToRemove.url, "PROFILE");
      } catch (err) {
        addLog(`Lỗi xóa target: ${err.message}`, "error");
        throw err;
      }
    }
    setTargets((prev) => {
      const updated = prev
        .filter((_, idx) => idx !== index)
        .map((item, idx) => ({ ...item, stt: idx + 1 }));
      setSuccessMessage(
        updated.length > 0
          ? `Đã cập nhật danh sách (${updated.length} trang cá nhân)`
          : null,
      );
      return updated;
    });
  };

  const handleClearTargets = async () => {
    if (isRunning) {
      throw new Error("Không thể xóa danh sách Trang cá nhân khi đang chạy seeding!");
    }
    try {
      const { deleted, targets: remaining } = await seedingApi.clearSeedingTargets("PROFILE");
      setTargets(remaining);
      setSuccessMessage(remaining.length ? `Danh sách có ${remaining.length} Trang cá nhân` : null);
      return deleted;
    } catch (err) {
      addLog(`Lỗi xóa danh sách: ${err.message}`, "error");
      throw err;
    }
  };

  const handleStart = async () => {
    if (otherRunning) {
      toast.warning(
        `Đang chạy seeding ${otherRunning.label}. Hãy dừng lô đó trước khi bắt đầu seeding mới.`,
        "ĐANG CÓ SEEDING CHẠY",
      );
      return;
    }

    if (targets.length === 0) {
      toast.warning("Vui lòng thêm ít nhất 1 trang cá nhân cần seeding!", "THIẾU MỤC TIÊU");
      return;
    }

    if (liveAccountsCount === 0) {
      toast.error(
        "Không có tài khoản Facebook nào khả dụng! Yêu cầu tài khoản phải có trạng thái 'Đã đăng nhập' và còn 'Live'. Vui lòng kiểm tra lại trang Quản lý tài khoản.",
        "KHÔNG CÓ TÀI KHOẢN KHẢ DỤNG"
      );
      return;
    }

    if (selectedUids.length === 0 && accountCount <= 0) {
      toast.warning(
        "Vui lòng chọn ít nhất 1 tài khoản để chạy seeding!",
        "CHƯA CHỌN TÀI KHOẢN"
      );
      return;
    }

    if (!delayMin || !delayMax || Number(delayMax) <= Number(delayMin)) {
      toast.warning(
        `Thời gian tối đa (${delayMax || 0}s) phải lớn hơn thời gian tối thiểu (${delayMin || 0}s)!`,
        "CẤU HÌNH THỜI GIAN KHÔNG HỢP LỆ"
      );
      return;
    }

    if (Number(delayMax) > 3600) {
      toast.warning(
        "Thời gian tối đa chỉ được nhập tối đa đến 3600 giây!",
        "CẤU HÌNH THỜI GIAN KHÔNG HỢP LỆ"
      );
      return;
    }

    try {
      setIsRunning(true);
      toast.info("Đang khởi tạo chiến dịch Seeding Trang cá nhân...", "BẮT ĐẦU");
      addLog(
        "Khởi tạo chiến dịch Seeding Trang cá nhân trên máy thật...",
        "info",
      );

      const campaign = await seedingApi.createSeedingCampaign({
        name: `Seeding Profile - ${new Date().toLocaleTimeString("vi-VN")}`,
        campaign_type: "PROFILE",
        actions: ["FOLLOW"],
        targets: targets.map((t) => ({
          url: t.url,
          display_name: t.display_name,
        })),
        uids: selectedUids.length > 0 ? selectedUids : undefined,
        account_count: selectedUids.length > 0 ? selectedUids.length : accountCount,
        chrome_threads: chromeThreads,
        delay_seconds_min: delayMin,
        delay_seconds_max: delayMax,
      });

      setCurrentCampaignId(campaign.id);
      const totalProfiles = campaign.total_targets || targets.length;
      addLog(
        `Đã khởi tạo ${totalProfiles} chiến dịch riêng biệt (${campaign.total_tasks} tác vụ). Bắt đầu thực thi...`,
        "success",
      );
      toast.success(
        `Chiến dịch đã được khởi chạy với ${totalProfiles} Trang cá nhân!`,
        "KHỞI CHẠY THÀNH CÔNG"
      );

      await seedingApi.startSeedingCampaign(campaign.id);
    } catch (e) {
      setIsRunning(false);
      addLog(`Lỗi khởi chạy seeding: ${e.message}`, "error");
      toast.error(e.message || "Không thể khởi chạy chiến dịch seeding!", "LỖI KHỞI CHẠY");
    }
  };

  const handleStopOther = async (other) => {
    try {
      await seedingApi.stopSeedingCampaign(other.id);
      setOtherRunning(null);
      addLog(`Đã dừng seeding ${other.label} (đang chạy ở trang khác).`, "warn");
      toast.warning(`Đã dừng seeding ${other.label}.`, "ĐÃ DỪNG");
    } catch (e) {
      toast.error(e.message || "Lỗi khi gửi yêu cầu dừng chiến dịch!", "LỖI");
    }
  };

  const handleStop = async () => {
    if (isStopping) return;
    setIsStopping(true);
    try {
      addLog(
        "Đang gửi yêu cầu dừng chiến dịch và đóng toàn bộ trình duyệt Chrome...",
        "warn",
      );
      toast.info("Đang dừng chiến dịch seeding...", "DỪNG CHIẾN DỊCH");
      if (currentCampaignId) {
        await seedingApi.stopSeedingCampaign(currentCampaignId);
      } else {
        await seedingApi.stopAllSeeding();
      }
      addLog("Đã dừng hẳn chiến dịch seeding thành công.", "warn");
      toast.warning("Đã dừng chiến dịch seeding.", "ĐÃ DỪNG");
    } catch (e) {
      addLog(`Lỗi khi dừng: ${e.message}`, "error");
      toast.error(e.message || "Lỗi khi gửi yêu cầu dừng chiến dịch!", "LỖI");
    } finally {
      setIsStopping(false);
      setIsRunning(false);
    }
  };

  return (
    <div className="w-full space-y-6 animate-fadeIn">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          <div className="w-11 h-11 rounded-xl bg-blue-600 flex items-center justify-center text-white shadow-sm shadow-blue-500/20 shrink-0">
            <UserCheck className="w-6 h-6 stroke-[2.2]" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
              Seeding Trang cá nhân
            </h1>
            <p className="text-xs text-slate-500 mt-1 font-normal">
              Tăng Follow và Like Trang cá nhân cho nhiều tài khoản cá nhân Facebook.
            </p>
          </div>
        </div>
      </div>

      {/* Step 1: Input Targets */}
      <ProfileTargetSection
        targets={targets}
        onAddTargets={handleAddTargets}
        onRemoveTarget={handleRemoveTarget}
        onClearTargets={handleClearTargets}
        successMessage={successMessage}
        isRunning={isRunning}
      />

      {/* Steps 2 & 3: Account Config & Delay */}
      <ProfileAccountConfig
        accountCount={accountCount}
        chromeThreads={chromeThreads}
        onChromeThreadsChange={setChromeThreads}
        maxChromeThreads={Math.min(20, liveAccountsCount, accountCount)}
        onAccountCountChange={(val) => {
          setAccountCount(val);
        }}
        availableAccounts={liveAccountsCount}
        liveAccounts={liveAccountsCount}
        totalAccounts={totalAccountsCount}
        minDelay={delayMin}
        maxDelay={delayMax}
        onMinDelayChange={setDelayMin}
        onMaxDelayChange={setDelayMax}
        onOpenAccountModal={() => {
          if (isRunning || isStopping) return;
          setIsAccountModalOpen(true);
        }}
        selectedUids={selectedUids}
        isRunning={isRunning || isStopping}
      />

      {/* Summary Cards */}
      <ProfileSummaryCards
        targets={targets}
        accountCount={accountCount}
        minDelay={delayMin}
        maxDelay={delayMax}
      />

      {/* Live Terminal */}
      <ProfileProgressTerminal logs={combinedLogs} isRunning={isRunning} onClearLogs={clearProgressLogs} />

      {/* Bottom Action Bar */}
      <ProfileActionBar
        isRunning={isRunning}
        isStopping={isStopping}
        onStart={handleStart}
        onStop={handleStop}
        disabled={
          targets.length === 0 ||
          !delayMin ||
          !delayMax ||
          Number(delayMax) <= Number(delayMin) ||
          Number(delayMax) > 3600
        }
        otherRunning={otherRunning}
        onStopOther={handleStopOther}
      />

      {/* Popup chọn tài khoản */}
      <AccountSelectModal
        isOpen={isAccountModalOpen}
        onClose={() => setIsAccountModalOpen(false)}
        selectedUids={selectedUids}
        onConfirm={(uids) => {
          setSelectedUids(uids);
          setAccountCount(uids.length);
          saveSelectedUids("PROFILE", uids);
        }}
        isRunning={isRunning || isStopping}
      />
    </div>
  );
}
