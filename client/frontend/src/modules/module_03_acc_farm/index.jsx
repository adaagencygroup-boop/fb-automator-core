"use client";
import React, { useState, useEffect } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import ComingSoon from "@/components/ComingSoon";
import FarmEngage from "./components/FarmEngage";
import FarmHistory from "./components/FarmHistory";
import TikTokDownloadView from "./components/TikTokDownloadView";
import { PostModeTabs } from "./components/PostModeTabs";
import { StatusPostView } from "./components/StatusPostView";
import { ReelsPostView } from "./components/ReelsPostView";
import PostCampaignsView from "./components/campaigns/PostCampaignsView";
import { api } from "@/services/api";
import { shouldRestoreProgressView } from "@/modules/module_03_acc_farm/postSessionUi";
export default function AccFarmModule({ subPage = "interact.post" }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [postMode, setPostMode] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("module_03_post_mode");
      if (saved && ["status", "reels", "story"].includes(saved)) {
        return saved;
      }
    }
    return "status";
  });
  useEffect(() => {
    const urlTab = searchParams?.get("tab");
    if (urlTab && ["status", "reels", "story"].includes(urlTab) && urlTab !== postMode) {
      setPostMode(urlTab);
      if (typeof window !== "undefined") {
        localStorage.setItem("module_03_post_mode", urlTab);
      }
    }
  }, [searchParams, postMode]);
  useEffect(() => {
    if (subPage !== "interact.post") return undefined;
    let cancelled = false;
    const checkActiveSession = async () => {
      try {
        const res = await api.get("/api/post/status");
        const d = res?.data ?? res;
        if (cancelled || !shouldRestoreProgressView(d)) return;
        if (!d.post_type || !["status", "reels", "story"].includes(d.post_type)) return;
        setPostMode(d.post_type);
        if (typeof window !== "undefined") {
          localStorage.setItem("module_03_post_mode", d.post_type);
        }
        const urlTab = searchParams?.get("tab");
        if (urlTab !== d.post_type) {
          router.replace(`/interact/post?tab=${d.post_type}`);
        }
      } catch {
      }
    };
    checkActiveSession();
    return () => {
      cancelled = true;
    };
  }, [subPage]);
  const applyModeChange = (mode) => {
    setPostMode(mode);
    if (typeof window !== "undefined") {
      localStorage.setItem("module_03_post_mode", mode);
    }
    router.replace(`/interact/post?tab=${mode}`);
  };
  const handleModeChange = (mode) => {
    if (mode === postMode) return;
    applyModeChange(mode);
  };
  if (subPage === "interact.engage") {
    return <FarmEngage />;
  }
  if (subPage === "interact.history") {
    return <FarmHistory />;
  }
  if (subPage === "interact.campaigns") {
    return <PostCampaignsView />;
  }
  if (subPage === "interact.tiktok") {
    return <TikTokDownloadView />;
  }
  if (subPage === "interact.post") {
    return (
      <div className="space-y-6 container mx-auto">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#0F172A]">Đăng bài Facebook</h1>
          <p className="mt-1 text-sm text-slate-500">Tự động đăng bài, đăng reels, đăng story lên Facebook.</p>
        </div>
        <div className="flex items-center justify-between flex-wrap gap-3 pb-1 border-b border-slate-200/60">
          <PostModeTabs
            currentMode={postMode}
            onChangeMode={handleModeChange}
          />
        </div>
        <div>
          <div className={postMode === "status" ? "block" : "hidden"}>
            <StatusPostView isActive={postMode === "status"} />
          </div>
          {postMode !== "status" && <ReelsPostView key={postMode} mode={postMode} />}
        </div>
      </div>
    );
  }
  return <ComingSoon />;
}