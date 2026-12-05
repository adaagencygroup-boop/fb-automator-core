"use client";
import React, {
  useState,
  useEffect,
  useRef,
  useMemo,
  useCallback,
} from "react";
import { Plus } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "@/lib/toast";
import { Skeleton as SharedSkeleton } from "@/components/ui/skeleton";
import { Button as SharedButton } from "@/components/ui/button";
import SharedConfirmDialog from "@/components/ui/confirm-dialog";
const Skeleton = SharedSkeleton as any;
const Button = SharedButton as any;
const ConfirmDialog = SharedConfirmDialog as any;

import { useUnsavedChanges } from "@/components/UnsavedChangesContext";

import { getAccounts } from "@/modules/module_02_account_manager/service";
import { PageHeader, normalizeAccount } from "../common";
import useSavedApis from "../../queries/useSavedApis";
import {
  useGroupSettings,
  useInvalidateGroupResults,
  useGenerateGroupPosts,
  useRunGroupCampaign,
  useStopGroupCampaign,
  useToggleGroupCampaign,
  useSaveGroupSettings,
  useSaveGroupCampaignDraft,
  useUploadGroupMedia,
  currentGroupCampaignQueryOptions,
  groupCampaignJobQueryOptions,
  scheduledGroupCampaignsQueryOptions,
} from "../../queries/queries";
import {
  useGenerateGroupComments,
  useRunCommentCampaign,
} from "../../queries/comment.mutations";
import CampaignInfoSection from "./CampaignInfoSection";
import GroupAccountSection from "./GroupAccountSection";
import GroupSettingsSection from "./GroupSettingsSection";
import GroupSourceSection from "./GroupSourceSection";
import GroupMediaSection from "./GroupMediaSection";
import GroupContentSection, {
  editorHtml,
} from "./GroupContentSection";
import { POST_SEPARATOR, splitPostContent } from "./contentPosts";
import GroupPostingSettingsSection from "./GroupPostingSettingsSection";
import GroupSummarySection from "./GroupSummarySection";
import GroupProgressSection from "./GroupProgressSection";
import GroupCommentRoutingSection, {
  COMMENT_ROUTING_MODES,
} from "./GroupCommentRoutingSection";
import GroupPostSafetySection from "./GroupPostSafetySection";
const localToday = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};
const suggestTodayScheduleTime = (minutesAhead = 10) => {
  const now = new Date();
  const target = new Date(now.getTime() + minutesAhead * 60_000);
  if (
    target.getDate() !== now.getDate() ||
    target.getMonth() !== now.getMonth() ||
    target.getFullYear() !== now.getFullYear()
  ) {
    return "23:59";
  }
  return `${String(target.getHours()).padStart(2, "0")}:${String(target.getMinutes()).padStart(2, "0")}`;
};
const formatTimezoneOffset = (date) => {
  const offsetMinutes = -date.getTimezoneOffset();
  const sign = offsetMinutes >= 0 ? "+" : "-";
  const abs = Math.abs(offsetMinutes);
  return `${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
};
const toScheduledIso = (dateStr, timeStr) => {
  const [year, month, day] = String(dateStr || "")
    .split("-")
    .map(Number);
  const [hour, minute] = String(timeStr || "")
    .split(":")
    .map(Number);
  if (!year || !month || !day || Number.isNaN(hour) || Number.isNaN(minute))
    return "";
  const localDate = new Date(year, month - 1, day, hour, minute, 0, 0);
  if (Number.isNaN(localDate.getTime())) return "";
  return `${dateStr}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:00${formatTimezoneOffset(localDate)}`;
};
import GroupActionBar from "./GroupActionBar";
import {
  clearGroupPostDraft,
  readGroupPostDraft,
  readGroupPostDraftMedia,
  writeGroupPostDraft,
  writeGroupPostDraftMedia,
} from "./draftStorage";
export default function GroupCampaignWorkspace({
  actionType = "POST",
  freshCampaign = false,
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const invalidateGroupResults = useInvalidateGroupResults();
  const isComment = actionType === "COMMENT";
  const draftScope = `${isComment ? "comment" : "post"}${freshCampaign ? "-new" : ""}`;
  const actionLabel = isComment ? "bình luận" : "đăng bài";
  const contentLabel = isComment ? "bình luận" : "bài viết";
  const editorRef = useRef(null);
  const draftBaselineRef = useRef(null);
  const draftUserEditedRef = useRef(false);
  const settingsHydratedRef = useRef(false);
  const { setUnsavedChanges } = useUnsavedChanges();
  const groupSettingsQuery = useGroupSettings();
  const generatePostsMutation = useGenerateGroupPosts();
  const generateCommentsMutation = useGenerateGroupComments();
  const runPostCampaignMutation = useRunGroupCampaign();
  const runCommentCampaignMutation = useRunCommentCampaign();
  const runCampaignMutation = isComment
    ? runCommentCampaignMutation
    : runPostCampaignMutation;
  const stopCampaignMutation = useStopGroupCampaign();
  const toggleCampaignMutation = useToggleGroupCampaign();
  const saveSettingsMutation = useSaveGroupSettings();
  const saveDraftMutation = useSaveGroupCampaignDraft();
  const uploadMediaMutation = useUploadGroupMedia();
  const [campaignId, setCampaignId] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [createAnotherDialogOpen, setCreateAnotherDialogOpen] = useState(false);
  const [campaignName, setCampaignName] = useState("");
  const [campaignDescription, setCampaignDescription] = useState("");
  const [campaignLocked, setCampaignLocked] = useState(false);
  const [isRerun, setIsRerun] = useState(false);
  const [accounts, setAccounts] = useState([]);
  const [accountsLoading, setAccountsLoading] = useState(true);
  const [selectedAccountKeys, setSelectedAccountKeys] = useState([]);
  const [isAccountLocked, setIsAccountLocked] = useState(false);
  const apiSource = useSavedApis();
  const selectApi = apiSource.select;
  const model = apiSource.selected?.model || "gpt-4o";
  const settingsLoading = groupSettingsQuery.isLoading;
  const [settingsAction, setSettingsAction] = useState("");
  const [settingsFeedback, setSettingsFeedback] = useState(null);
  const [isSettingsLocked, setIsSettingsLocked] = useState(false);
  const [confirmedApi, setConfirmedApi] = useState("");
  const apiSignature = JSON.stringify(apiSource.selected);
  const settingsConfirmed = isSettingsLocked && confirmedApi === apiSignature;
  const [threads, setThreads] = useState("1");
  const [browserMode, setBrowserMode] = useState("visible");
  const [restMinutes, setRestMinutes] = useState("10");
  const [maxPosts, setMaxPosts] = useState("10");
  const [groupSource, setGroupSource] = useState("search");
  const [groupFile, setGroupFile] = useState(null);
  const [customGroups, setCustomGroups] = useState([]);
  const [groupSearch, setGroupSearch] = useState("");
  const [groupFilter, setGroupFilter] = useState("");
  const [selectedGroupKeys, setSelectedGroupKeys] = useState([]);
  const [isGroupSourceLocked, setIsGroupSourceLocked] = useState(false);
  const [mediaFiles, setMediaFiles] = useState([]);
  const [savedMedia, setSavedMedia] = useState([]);
  const [minMedia, setMinMedia] = useState("1");
  const [maxMedia, setMaxMedia] = useState("2");
  const [maxMediaTouched, setMaxMediaTouched] = useState(false);
  const [isMediaLocked, setIsMediaLocked] = useState(false);
  const selectedMediaCount = mediaFiles.length + savedMedia.length;
  useEffect(() => {
    if (selectedMediaCount > 0) {
      setMaxMedia((current) => {
        if (!maxMediaTouched) return String(Math.min(2, selectedMediaCount));
        return String(Math.min(Number(current) || 2, selectedMediaCount));
      });
    }
  }, [maxMediaTouched, selectedMediaCount]);
  const handleMaxMediaChange = (value) => {
    setMaxMediaTouched(true);
    setMaxMedia(value);
  };
  const [prompt, setPrompt] = useState("");
  const [aiCount, setAiCount] = useState("1");
  const [posts, setPosts] = useState<string[]>([]);
  const [activePost, setActivePost] = useState(0);
  const [isGenerating, setIsGenerating] = useState(false);
  const postAiControllerRef = useRef(null);
  const [hasGeneratedContent, setHasGeneratedContent] = useState(false);
  const [isContentLocked, setIsContentLocked] = useState(false);
  const [delayMin, setDelayMin] = useState("10");
  const [delayMax, setDelayMax] = useState("60");
  const [delayUnit, setDelayUnit] = useState("seconds");
  const [scheduleEnabled, setScheduleEnabled] = useState(false);
  const [scheduleTimes, setScheduleTimes] = useState(() => [
    suggestTodayScheduleTime(),
  ]);
  const [scheduledJobs, setScheduledJobs] = useState([]);
  const [cancellingScheduledId, setCancellingScheduledId] = useState(null);
  const [commentsPerGroup, setCommentsPerGroup] = useState("1");
  const [commentRoutingMode, setCommentRoutingMode] =
    useState("balanced_rotation");
  const [recentPostMinutes, setRecentPostMinutes] = useState("30");
  const [postPhaseMin, setPostPhaseMin] = useState("180");
  const [postPhaseMax, setPostPhaseMax] = useState("480");
  const [postFailureLimit, setPostFailureLimit] = useState("3");
  const [postWarmInteraction, setPostWarmInteraction] = useState(true);
  const [postTransformContent, setPostTransformContent] = useState(true);
  const [isPostingSettingsLocked, setIsPostingSettingsLocked] = useState(false);
  const [runState, setRunState] = useState("idle");
  const [campaignProgress, setCampaignProgress] = useState(null);
  const [draftReady, setDraftReady] = useState(false);
  const [formResetVersion, setFormResetVersion] = useState(0);
  const rerunUidsRef = useRef(null);
  const rerunNoticeCampaignRef = useRef(null);
  const lastUnsavedStateRef = useRef({ dirty: null, scope: null });
  useEffect(() => {
    let cancelled = false;
    let rerunCleanupTimer = null;
    const restoreDraft = async () => {
      try {
        const stored = freshCampaign
          ? null
          : sessionStorage.getItem("fb_rerun_campaign");
        if (stored) {
          const data = JSON.parse(stored);
          if (String(data?.action_type || "").toUpperCase() === actionType) {
            rerunCleanupTimer = window.setTimeout(() => {
              sessionStorage.removeItem("fb_rerun_campaign");
            }, 1000);
            if (data.campaign_id) setCampaignId(data.campaign_id);
            if (data.name) setCampaignName(data.name);
            if (data.description) setCampaignDescription(data.description);
            setIsRerun(true);
            const cfg = data.config || {};
            if (cfg.account_uids?.length) {
              rerunUidsRef.current = cfg.account_uids;
              setSelectedAccountKeys(cfg.account_uids);
            }
            if (cfg.groups?.length) {
              const normalizedGroups = cfg.groups.map((g, index) => ({
                ...g,
                key:
                  g.key ||
                  (g.uid ? `group_${g.uid}` : null) ||
                  g.url ||
                  g.id ||
                  `group_${index}`,
              }));
              setGroupSource("search");
              setCustomGroups(normalizedGroups);
              setSelectedGroupKeys(normalizedGroups.map((g) => g.key));
            }
            if (cfg.posts?.length) {
              setPosts(cfg.posts);
              setAiCount(cfg.posts.length > 1 ? "multiple" : "1");
              setPrompt(cfg.posts.join(`\n${POST_SEPARATOR}\n`));
              setHasGeneratedContent(false);
            }
            if (Array.isArray(cfg.media) && cfg.media.length > 0) {
              setSavedMedia(cfg.media);
            }
            if (cfg.settings) {
              if (cfg.settings.credential_id !== undefined)
                selectApi(cfg.settings.credential_id);
              if (cfg.settings.max_posts !== undefined)
                setMaxPosts(String(cfg.settings.max_posts));
              if (cfg.settings.threads)
                setThreads(String(cfg.settings.threads));
              if (cfg.settings.headless !== undefined)
                setBrowserMode(cfg.settings.headless ? "hidden" : "visible");
              if (cfg.settings.rest_minutes !== undefined)
                setRestMinutes(String(cfg.settings.rest_minutes));
              if (cfg.settings.delay_unit !== undefined)
                setDelayUnit(String(cfg.settings.delay_unit));
              if (cfg.settings.delay_input_min !== undefined)
                setDelayMin(String(cfg.settings.delay_input_min));
              else if (cfg.settings.delay_min !== undefined)
                setDelayMin(
                  String(
                    cfg.settings.delay_unit === "minutes"
                      ? Number(cfg.settings.delay_min) / 60
                      : cfg.settings.delay_min,
                  ),
                );
              if (cfg.settings.delay_input_max !== undefined)
                setDelayMax(String(cfg.settings.delay_input_max));
              else if (cfg.settings.delay_max !== undefined)
                setDelayMax(
                  String(
                    cfg.settings.delay_unit === "minutes"
                      ? Number(cfg.settings.delay_max) / 60
                      : cfg.settings.delay_max,
                  ),
                );
              if (cfg.settings.comments_per_group !== undefined)
                setCommentsPerGroup(String(cfg.settings.comments_per_group));
              if (cfg.settings.comment_routing_mode !== undefined)
                setCommentRoutingMode(
                  COMMENT_ROUTING_MODES.some(
                    (mode) => mode.id === cfg.settings.comment_routing_mode,
                  )
                    ? cfg.settings.comment_routing_mode
                    : "balanced_rotation",
                );
              if (!isComment && cfg.settings.post_routing_mode !== undefined)
                setCommentRoutingMode(
                  ["balanced_rotation", "shared_dedupe"].includes(
                    cfg.settings.post_routing_mode,
                  )
                    ? cfg.settings.post_routing_mode
                    : "balanced_rotation",
                );
              if (cfg.settings.recent_post_minutes !== undefined)
                setRecentPostMinutes(String(cfg.settings.recent_post_minutes));
              if (cfg.settings.min_media !== undefined)
                setMinMedia(String(cfg.settings.min_media));
              if (cfg.settings.max_media !== undefined) {
                setMaxMedia(String(cfg.settings.max_media));
                setMaxMediaTouched(true);
              }
              if (cfg.settings.post_phase_min !== undefined)
                setPostPhaseMin(String(cfg.settings.post_phase_min));
              if (cfg.settings.post_phase_max !== undefined)
                setPostPhaseMax(String(cfg.settings.post_phase_max));
              if (cfg.settings.post_failure_limit !== undefined)
                setPostFailureLimit(String(cfg.settings.post_failure_limit));
              if (cfg.settings.post_warm_interaction !== undefined)
                setPostWarmInteraction(
                  Boolean(cfg.settings.post_warm_interaction),
                );
              if (cfg.settings.post_transform_content !== undefined)
                setPostTransformContent(
                  Boolean(cfg.settings.post_transform_content),
                );
              if (cfg.settings.comment_phase_min !== undefined)
                setPostPhaseMin(String(cfg.settings.comment_phase_min));
              if (cfg.settings.comment_phase_max !== undefined)
                setPostPhaseMax(String(cfg.settings.comment_phase_max));
              if (cfg.settings.comment_failure_limit !== undefined)
                setPostFailureLimit(String(cfg.settings.comment_failure_limit));
              if (cfg.settings.comment_warm_interaction !== undefined)
                setPostWarmInteraction(
                  Boolean(cfg.settings.comment_warm_interaction),
                );
              if (cfg.settings.comment_transform_content !== undefined)
                setPostTransformContent(
                  Boolean(cfg.settings.comment_transform_content),
                );
            }
            setScheduleEnabled(false);
            setScheduleTimes([suggestTodayScheduleTime()]);
            const rerunNoticeKey = String(
              data.campaign_id || `${actionType}:${data.name || "unknown"}`,
            );
            if (rerunNoticeCampaignRef.current !== rerunNoticeKey) {
              rerunNoticeCampaignRef.current = rerunNoticeKey;
              toast.info(
                `Đã nạp lại cấu hình từ chiến dịch "${data.name}". Vui lòng rà soát lại các bước trước khi bắt đầu.`,
                "CHẾ ĐỘ CHẠY LẠI",
              );
            }
            return;
          }
        }
        const draft = readGroupPostDraft(draftScope);
        if (draft) {
          if (draft.campaignId !== undefined) setCampaignId(draft.campaignId);
          if (draft.campaignName !== undefined)
            setCampaignName(draft.campaignName);
          if (draft.campaignDescription !== undefined)
            setCampaignDescription(draft.campaignDescription);
          if (draft.campaignLocked !== undefined)
            setCampaignLocked(draft.campaignLocked);
          if (Array.isArray(draft.selectedAccountKeys))
            setSelectedAccountKeys(draft.selectedAccountKeys);
          if (draft.isAccountLocked !== undefined)
            setIsAccountLocked(draft.isAccountLocked);
          if (draft.credentialId !== undefined) selectApi(draft.credentialId);
          if (draft.threads !== undefined) setThreads(draft.threads);
          if (draft.browserMode === "hidden" || draft.browserMode === "visible")
            setBrowserMode(draft.browserMode);
          if (draft.restMinutes !== undefined)
            setRestMinutes(draft.restMinutes);
          if (draft.maxPosts !== undefined) setMaxPosts(draft.maxPosts);
          if (draft.isSettingsLocked !== undefined)
            setIsSettingsLocked(draft.isSettingsLocked);
          if (draft.confirmedApi !== undefined)
            setConfirmedApi(draft.confirmedApi);
          if (draft.groupSource !== undefined)
            setGroupSource(draft.groupSource);
          if (draft.groupFile !== undefined) setGroupFile(draft.groupFile);
          if (draft.customGroups !== undefined)
            setCustomGroups(draft.customGroups);
          if (draft.groupSearch !== undefined)
            setGroupSearch(draft.groupSearch);
          if (draft.groupFilter !== undefined)
            setGroupFilter(draft.groupFilter);
          if (Array.isArray(draft.selectedGroupKeys))
            setSelectedGroupKeys(draft.selectedGroupKeys);
          if (draft.isGroupSourceLocked !== undefined)
            setIsGroupSourceLocked(draft.isGroupSourceLocked);
          if (Array.isArray(draft.savedMedia)) setSavedMedia(draft.savedMedia);
          if (draft.minMedia !== undefined) setMinMedia(draft.minMedia);
          if (draft.maxMedia !== undefined) setMaxMedia(draft.maxMedia);
          setMaxMediaTouched(
            draft.maxMediaTouched ??
              (draft.maxMedia !== undefined && String(draft.maxMedia) !== "2"),
          );
          if (draft.isMediaLocked !== undefined)
            setIsMediaLocked(draft.isMediaLocked);
          if (draft.prompt !== undefined) setPrompt(draft.prompt);
          if (draft.aiCount !== undefined) {
            const legacyGeneratedCount =
              isComment &&
              draft.hasGeneratedContent &&
              Number(draft.aiCount) > 1;
            setAiCount(
              draft.aiCount === "duplicate" || legacyGeneratedCount
                ? "1"
                : draft.aiCount,
            );
          }
          if (Array.isArray(draft.posts)) setPosts(draft.posts);
          if (draft.activePost !== undefined) setActivePost(draft.activePost);
          if (draft.hasGeneratedContent !== undefined)
            setHasGeneratedContent(draft.hasGeneratedContent);
          if (draft.isContentLocked !== undefined)
            setIsContentLocked(draft.isContentLocked);
          if (draft.delayMin !== undefined) setDelayMin(draft.delayMin);
          if (draft.delayMax !== undefined) setDelayMax(draft.delayMax);
          if (draft.delayUnit !== undefined) setDelayUnit(draft.delayUnit);
          if (draft.scheduleEnabled !== undefined)
            setScheduleEnabled(draft.scheduleEnabled);
          if (Array.isArray(draft.scheduleTimes))
            setScheduleTimes(draft.scheduleTimes);
          else if (draft.scheduleTime) setScheduleTimes([draft.scheduleTime]);
          if (draft.commentsPerGroup !== undefined)
            setCommentsPerGroup(String(draft.commentsPerGroup));
          if (draft.commentRoutingMode)
            setCommentRoutingMode(
              COMMENT_ROUTING_MODES.some(
                (mode) => mode.id === draft.commentRoutingMode,
              )
                ? draft.commentRoutingMode
                : "balanced_rotation",
            );
          if (draft.recentPostMinutes !== undefined)
            setRecentPostMinutes(String(draft.recentPostMinutes));
          if (draft.postPhaseMin !== undefined)
            setPostPhaseMin(String(draft.postPhaseMin));
          if (draft.postPhaseMax !== undefined)
            setPostPhaseMax(String(draft.postPhaseMax));
          if (draft.postFailureLimit !== undefined)
            setPostFailureLimit(String(draft.postFailureLimit));
          if (draft.postWarmInteraction !== undefined)
            setPostWarmInteraction(Boolean(draft.postWarmInteraction));
          if (draft.postTransformContent !== undefined)
            setPostTransformContent(Boolean(draft.postTransformContent));
          if (draft.commentPhaseMin !== undefined)
            setPostPhaseMin(String(draft.commentPhaseMin));
          if (draft.commentPhaseMax !== undefined)
            setPostPhaseMax(String(draft.commentPhaseMax));
          if (draft.commentFailureLimit !== undefined)
            setPostFailureLimit(String(draft.commentFailureLimit));
          if (draft.commentWarmInteraction !== undefined)
            setPostWarmInteraction(Boolean(draft.commentWarmInteraction));
          if (draft.commentTransformContent !== undefined)
            setPostTransformContent(Boolean(draft.commentTransformContent));
          if (draft.isPostingSettingsLocked !== undefined)
            setIsPostingSettingsLocked(draft.isPostingSettingsLocked);
          setMediaFiles(await readGroupPostDraftMedia(draftScope));
        }
      } catch (e) {
        console.warn(`Lỗi khôi phục cấu hình ${actionLabel} nhóm:`, e);
      } finally {
        if (!cancelled) setDraftReady(true);
      }
    };
    restoreDraft();
    return () => {
      cancelled = true;
      if (rerunCleanupTimer) clearTimeout(rerunCleanupTimer);
    };
  }, [
    actionLabel,
    actionType,
    draftScope,
    freshCampaign,
    isComment,
    selectApi,
  ]);
  useEffect(() => {
    if (
      !draftReady ||
      settingsLoading ||
      accountsLoading ||
      apiSource.loading ||
      isRerun
    )
      return;
    const draft = {
      campaignId,
      campaignName,
      campaignDescription,
      campaignLocked,
      selectedAccountKeys,
      isAccountLocked,
      credentialId: apiSource.selectedId,
      threads,
      browserMode,
      restMinutes,
      maxPosts,
      isSettingsLocked,
      confirmedApi,
      groupSource,
      groupFile,
      customGroups,
      groupSearch,
      groupFilter,
      selectedGroupKeys,
      isGroupSourceLocked,
      savedMedia,
      minMedia,
      maxMedia,
      maxMediaTouched,
      isMediaLocked,
      prompt,
      aiCount,
      posts,
      activePost,
      hasGeneratedContent,
      isContentLocked,
      delayMin,
      delayMax,
      delayUnit,
      scheduleEnabled,
      scheduleTimes,
      commentsPerGroup,
      commentRoutingMode,
      recentPostMinutes,
      postPhaseMin,
      postPhaseMax,
      postFailureLimit,
      postWarmInteraction,
      postTransformContent,
      commentPhaseMin: postPhaseMin,
      commentPhaseMax: postPhaseMax,
      commentFailureLimit: postFailureLimit,
      commentWarmInteraction: postWarmInteraction,
      commentTransformContent: postTransformContent,
      isPostingSettingsLocked,
    };
    const draftSnapshot = JSON.stringify(draft);
    if (draftBaselineRef.current === null || !draftUserEditedRef.current) {
      draftBaselineRef.current = draftSnapshot;
      draftUserEditedRef.current = false;
      writeGroupPostDraft(draft, draftScope);
      if (
        lastUnsavedStateRef.current.dirty !== false ||
        lastUnsavedStateRef.current.scope !== draftScope
      ) {
        lastUnsavedStateRef.current = { dirty: false, scope: draftScope };
        setUnsavedChanges(false);
      }
      return;
    }
    writeGroupPostDraft(draft, draftScope);
    const hasUnsavedChanges =
      draftUserEditedRef.current && draftSnapshot !== draftBaselineRef.current;
    if (
      lastUnsavedStateRef.current.dirty !== hasUnsavedChanges ||
      lastUnsavedStateRef.current.scope !== draftScope
    ) {
      lastUnsavedStateRef.current = {
        dirty: hasUnsavedChanges,
        scope: draftScope,
      };
      setUnsavedChanges(hasUnsavedChanges, async () => {
        await clearGroupPostDraft(draftScope);
        await writeGroupPostDraftMedia([], draftScope);
      });
    }
  }, [
    draftReady,
    settingsLoading,
    accountsLoading,
    apiSource.loading,
    isRerun,
    campaignId,
    campaignName,
    campaignDescription,
    campaignLocked,
    draftScope,
    selectedAccountKeys,
    isAccountLocked,
    apiSource.selectedId,
    threads,
    browserMode,
    restMinutes,
    maxPosts,
    isSettingsLocked,
    confirmedApi,
    groupSource,
    groupFile,
    customGroups,
    groupSearch,
    groupFilter,
    selectedGroupKeys,
    isGroupSourceLocked,
    savedMedia,
    minMedia,
    maxMedia,
    maxMediaTouched,
    isMediaLocked,
    prompt,
    aiCount,
    posts,
    activePost,
    hasGeneratedContent,
    isContentLocked,
    delayMin,
    delayMax,
    delayUnit,
    scheduleEnabled,
    scheduleTimes,
    commentsPerGroup,
    commentRoutingMode,
    recentPostMinutes,
    postPhaseMin,
    postPhaseMax,
    postFailureLimit,
    postWarmInteraction,
    postTransformContent,
    isPostingSettingsLocked,
    setUnsavedChanges,
  ]);
  useEffect(() => () => setUnsavedChanges(false), [setUnsavedChanges]);
  useEffect(() => {
    if (!draftReady || isRerun) return;
    writeGroupPostDraftMedia(mediaFiles, draftScope);
  }, [draftReady, isRerun, mediaFiles, draftScope]);
  const loadAccounts = async () => {
    setAccountsLoading(true);
    try {
      const data = await getAccounts();
      const rawList = Array.isArray(data) ? data : data?.accounts || [];
      const rows = rawList.map(normalizeAccount);
      setAccounts(rows);
      const targetUids = rerunUidsRef.current;
      if (targetUids && targetUids.length > 0) {
        const matchedKeys = rows
          .filter((acc) => targetUids.includes(acc.uid))
          .map((acc) => acc.key);
        if (matchedKeys.length > 0) {
          setSelectedAccountKeys(matchedKeys);
          return;
        }
      }
      setSelectedAccountKeys((current) => {
        const validKeys = new Set(rows.map((account) => account.key));
        const filteredCurrent = current.filter((key) => validKeys.has(key));
        if (filteredCurrent.length > 0) return filteredCurrent;
        const preferredKeys = rows
          .filter((account) => account.status !== "DIE")
          .slice(0, 4)
          .map((account) => account.key);
        return preferredKeys.length > 0
          ? preferredKeys
          : rows.slice(0, 4).map((account) => account.key);
      });
    } catch (err) {
      console.warn("Lỗi nạp tài khoản từ Module 2:", err);
      setAccounts([]);
      setSelectedAccountKeys([]);
    } finally {
      setAccountsLoading(false);
    }
  };
  useEffect(() => {
    const targetUids = rerunUidsRef.current;
    if (targetUids && targetUids.length > 0 && accounts.length > 0) {
      const matchedKeys = accounts
        .filter((acc) => targetUids.includes(acc.uid))
        .map((acc) => acc.key);
      if (matchedKeys.length > 0) {
        setSelectedAccountKeys(matchedKeys);
      }
    }
  }, [accounts, draftReady]);
  useEffect(() => {
    Promise.resolve().then(loadAccounts);
    const data = groupSettingsQuery.data;
    if (data && !settingsHydratedRef.current) {
      settingsHydratedRef.current = true;
      const rerun = JSON.parse(
        sessionStorage.getItem("fb_rerun_campaign") || "null",
      );
      if (
        String(rerun?.action_type || "").toUpperCase() !== actionType &&
        !readGroupPostDraft(draftScope)
      ) {
        setThreads(String(data.threads));
        setBrowserMode(data.headless ? "hidden" : "visible");
        setRestMinutes(String(data.rest_minutes));
        setMaxPosts(String(data.max_posts));
      }
    }
    const error = groupSettingsQuery.error as any;
    if (error?.status) {
      setSettingsFeedback({
        type: "error",
        title: "Lỗi nạp cấu hình",
        message: error.message || "Không đọc được cấu hình local",
      });
    }
  }, [actionType, draftScope, groupSettingsQuery.data, groupSettingsQuery.error]);
  const loadScheduledJobs = useCallback(async () => {
    try {
      const data = await queryClient.fetchQuery(scheduledGroupCampaignsQueryOptions());
      setScheduledJobs(Array.isArray(data?.items) ? data.items : []);
    } catch {}
  }, [queryClient]);
  useEffect(() => {
    let cancelled = false;
    void loadScheduledJobs();
    if (freshCampaign)
      return () => {
        cancelled = true;
      };
    queryClient.fetchQuery(currentGroupCampaignQueryOptions())
      .then((job) => {
        if (cancelled) return;
        if (!job?.job_id) {
          window.localStorage.removeItem("fb-group-campaign-active");
          return;
        }
        const terminal = [
          "COMPLETED",
          "PARTIAL",
          "STOPPED",
          "CANCELLED",
          "FAILED",
        ].includes(job.status);
        if (terminal) {
          invalidateGroupResults();
          window.localStorage.removeItem("fb-group-campaign-active");
          return;
        }
        if (job.action_type !== actionType) return;
        setCampaignProgress(job);
        setJobId(job.job_id);
        setCampaignId(job.campaign_id);
        window.localStorage.setItem("fb-group-campaign-active", String(job.job_id));
        setRunState(
          job.status === "SCHEDULED"
            ? "pending"
            : job.status === "QUEUED"
              ? "starting"
              : job.status === "PAUSED"
                ? "paused"
                : "running",
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [actionType, freshCampaign, invalidateGroupResults, loadScheduledJobs, queryClient]);
  useEffect(() => {
    if (scheduledJobs.length === 0 && runState !== "pending") return undefined;
    const timer = window.setInterval(() => {
      void loadScheduledJobs();
    }, 15000);
    return () => window.clearInterval(timer);
  }, [scheduledJobs.length, runState, loadScheduledJobs]);
  useEffect(() => {
    if (!jobId) return undefined;
    let cancelled = false;
    let timer;
    const poll = async () => {
      try {
        const job = await queryClient.fetchQuery(groupCampaignJobQueryOptions(jobId));
        if (cancelled) return;
        setCampaignProgress(job);
        const terminal = [
          "COMPLETED",
          "PARTIAL",
          "STOPPED",
          "CANCELLED",
          "FAILED",
        ].includes(job.status);
        if (terminal) {
          invalidateGroupResults();
          void loadScheduledJobs();
          window.localStorage.removeItem("fb-group-campaign-active");
          setRunState("idle");
          setJobId(null);
          if (
            job.status === "COMPLETED" ||
            (job.status === "PARTIAL" && job.success > 0)
          ) {
            const title =
              job.campaign_name || job.name || `Chiến dịch ${actionLabel} nhóm`;
            const detail =
              job.message ||
              `${job.success || 0}/${job.total || 0} lượt ${actionLabel} thành công.`;
            toast.success({
              key: `group-${draftScope}-completed-${job.job_id}`,
              title: "CHIẾN DỊCH HOÀN TẤT",
              message: `${title}: ${detail}`,
              duration: 8000,
            });
          } else if (job.status === "STOPPED") {
            toast.info(
              job.message || "Chiến dịch đã dừng theo yêu cầu",
              "ĐÃ DỪNG CHIẾN DỊCH",
            );
          } else {
            toast.error(job.message, "CHIẾN DỊCH KẾT THÚC");
          }
          return;
        }
        setRunState(
          job.status === "SCHEDULED"
            ? "pending"
            : job.status === "QUEUED"
              ? "starting"
              : job.status === "PAUSED"
                ? "paused"
                : "running",
        );
        timer = window.setTimeout(poll, 1000);
      } catch (error) {
        if (!cancelled) {
          setSettingsFeedback({
            type: "error",
            message: error.message || "Mất kết nối khi theo dõi chiến dịch",
          });
          timer = window.setTimeout(poll, 3000);
        }
      }
    };
    poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId, invalidateGroupResults, queryClient]);
  const currentGroupPool = useMemo(() => {
    if (groupSource === "file" || groupSource === "paste") {
      return groupFile?.groups || [];
    }
    return customGroups || [];
  }, [groupSource, groupFile, customGroups]);
  const selectedAccounts = accounts.filter((account) =>
    selectedAccountKeys.includes(account.key),
  );
  const selectedAccountCount = selectedAccounts.length;
  useEffect(() => {
    if (accountsLoading || !draftReady) return;
    const maxThreads = Math.min(10, Math.max(1, selectedAccountCount));
    setThreads((current) => {
      const value = Number(current);
      if (!Number.isInteger(value) || value < 1) return "1";
      return String(Math.min(value, maxThreads));
    });
  }, [accountsLoading, draftReady, selectedAccountCount]);
  const selectedGroups = currentGroupPool.filter((group) =>
    selectedGroupKeys.includes(group.key),
  );
  const activeGroupsCount = selectedGroups.length;
  const isMultiplePostContent = aiCount === "multiple" || Number(aiCount) > 1;
  const postContentCount = isMultiplePostContent
    ? splitPostContent(prompt).length
    : Number(Boolean(prompt.trim()));
  const generatedCount =
    hasGeneratedContent && !isMultiplePostContent
      ? posts.filter((post) =>
          String(post || "")
            .replace(/<[^>]*>/g, "")
            .trim(),
        ).length
      : postContentCount;
  const effectiveCommentsPerGroup =
    commentRoutingMode === "recent_first"
      ? 1
      : Math.min(20, Math.max(1, Math.trunc(Number(commentsPerGroup) || 1)));
  const commentAccountMultiplier =
    isComment && commentRoutingMode === "shared_dedupe"
      ? selectedAccountCount
      : 1;
  const totalPlanned =
    activeGroupsCount *
    (scheduleEnabled ? scheduleTimes.length : 1) *
    (isComment ? effectiveCommentsPerGroup * commentAccountMultiplier : 1);
  const hasApiKey = Boolean(apiSource.selected) && !apiSource.loading;
  const liveAccountsCount = useMemo(() => {
    return selectedAccounts.filter((acc) => acc.status === "LIVE").length;
  }, [selectedAccounts]);
  const modelDisplayName = useMemo(() => {
    if (model === "deepseek-v4-flash" || model === "deepseek-flash")
      return "DeepSeek V4 Flash";
    if (model === "gpt-4o") return "OpenAI GPT-4o";
    if (model === "gpt-4o-mini") return "OpenAI GPT-4o mini";
    if (model?.startsWith("gemini-")) {
      return model
        .split("-")
        .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
        .join(" ");
    }
    return apiSource.selected?.hint
      ? `${model} (${apiSource.selected.hint})`
      : model;
  }, [model, apiSource.selected]);
  const normalizedSettings = () => {
    const maxAllowedThreads = Math.min(10, Math.max(1, selectedAccountCount));
    const parsedThreads =
      threads === "" || threads === null || threads === undefined
        ? 1
        : Number(threads);
    const values = {
      model,
      credential_id: apiSource.selectedId,
      threads: parsedThreads,
      headless: browserMode === "hidden",
      rest_minutes: Number(restMinutes),
      max_posts: Number(maxPosts),
    };
    if (
      !Number.isInteger(values.threads) ||
      values.threads < 1 ||
      values.threads > maxAllowedThreads
    ) {
      throw new Error(
        `Số luồng phải là số nguyên từ 1 đến ${maxAllowedThreads}`,
      );
    }
    if (
      !Number.isInteger(values.rest_minutes) ||
      values.rest_minutes < 0 ||
      values.rest_minutes > 1440
    ) {
      throw new Error("Thời gian nghỉ phải là số nguyên từ 0 đến 1440 phút");
    }
    if (
      !Number.isInteger(values.max_posts) ||
      values.max_posts < 1 ||
      values.max_posts > 1000
    ) {
      throw new Error("Số bài viết tối đa phải là số nguyên từ 1 đến 1.000");
    }
    return values;
  };
  const handleSaveSettings = async (shouldScroll = true, notify = true) => {
    setSettingsAction("saving");
    setSettingsFeedback(null);
    try {
      await saveSettingsMutation.mutateAsync(normalizedSettings());
      setSettingsFeedback({
        type: "success",
        message: "Đã lưu cấu hình trên máy này",
      });
      if (notify)
        toast.success(
          "Đã lưu cấu hình trên máy này thành công.",
          "LƯU THÀNH CÔNG",
        );
      setIsSettingsLocked(true);
      setConfirmedApi(apiSignature);
      if (shouldScroll) {
        setTimeout(() => {
          const step3Element = document.getElementById("step-4-group-source");
          if (step3Element) {
            step3Element.scrollIntoView({ behavior: "smooth", block: "start" });
          }
        }, 120);
      }
      return true;
    } catch (error) {
      setSettingsFeedback({
        type: "error",
        title: "Lỗi lưu cấu hình",
        message: error.message || "Không thể lưu cấu hình",
      });
      return false;
    } finally {
      setSettingsAction("");
    }
  };
  const cancelPostGeneration = () => {
    postAiControllerRef.current?.abort();
    postAiControllerRef.current = null;
    setIsGenerating(false);
    setSettingsFeedback((current) =>
      current?.source === "ai" ? null : current,
    );
  };
  const generatePosts = async (requestedCount) => {
    if (isMultiplePostContent) return;
    const amount = Math.max(
      1,
      Math.min(20, Math.trunc(Number(requestedCount)) || 1),
    );
    const isDup = amount === 1;
    if (!prompt.trim()) {
      setSettingsFeedback({
        source: "ai",
        type: "error",
        message:
          "Hãy nhập nội dung gốc hoặc mô tả trước khi tạo nội dung tự động",
      });
      toast.warning(
        "Hãy nhập nội dung gốc trước khi tạo nội dung tự động!",
        "THIẾU NỘI DUNG",
      );
      return;
    }
    if (prompt.length > 2000) {
      toast.warning(
        "Hệ thống tạo nội dung tự động chỉ nhận tối đa 2.000 ký tự nội dung gốc.",
        "NỘI DUNG QUÁ DÀI",
      );
      return;
    }
    if (!hasApiKey) {
      setSettingsFeedback({
        source: "ai",
        type: "error",
        message:
          "Chưa cấu hình kết nối trí tuệ nhân tạo cho mô hình đã chọn. Bạn vẫn có thể dùng nội dung gốc trực tiếp mà không cần tạo tự động.",
      });
      toast.error(
        "Chưa cấu hình kết nối trí tuệ nhân tạo. Bạn vẫn có thể dùng nội dung gốc trực tiếp!",
        "CHƯA CÓ KẾT NỐI",
      );
      return;
    }
    const controller = new AbortController();
    postAiControllerRef.current = controller;
    setIsGenerating(true);
    setSettingsFeedback(null);
    try {
      const generationInput = {
          model,
          credential_id: apiSource.selectedId,
          prompt: prompt.trim(),
          count: amount,
      };
      const result = await (isComment ? generateCommentsMutation : generatePostsMutation)
        .mutateAsync({ data: generationInput, signal: controller.signal });
      if (controller.signal.aborted) return;
      const generatedContent = result[isComment ? "comments" : "posts"] || [];
      const generatedPosts = isDup
        ? generatedContent.slice(0, 1)
        : generatedContent;
      setPosts(generatedPosts);
      setActivePost(0);
      setHasGeneratedContent(true);
      toast.success(
        isDup
          ? `Đã tạo thành công 1 ${contentLabel} tự động!`
          : `Đã tạo thành công ${generatedPosts.length} ${contentLabel} tự động!`,
        "TẠO NỘI DUNG THÀNH CÔNG",
      );
      setSettingsFeedback({
        source: "ai",
        type: "success",
        message: `Đã tạo ${generatedPosts.length} ${contentLabel} bằng ${modelDisplayName}`,
      });
    } catch (error) {
      if (controller.signal.aborted) return;
      toast.error(
        error.message || "Không thể tạo nội dung tự động",
        "LỖI TẠO NỘI DUNG",
      );
      setSettingsFeedback({
        source: "ai",
        type: "error",
        message: error.message || "Không thể tạo nội dung tự động",
      });
    } finally {
      if (postAiControllerRef.current === controller) {
        postAiControllerRef.current = null;
        setIsGenerating(false);
      }
    }
  };
  const appendCampaignLog = (level, message) => {
    setCampaignProgress((current) => ({
      ...(current || {}),
      logs: [
        ...(current?.logs || []),
        { time: new Date().toISOString().slice(0, 19), level, message },
      ],
    }));
  };
  const handleStart = async () => {
    const trimmedCampaignName = (campaignName || "").trim();
    const activeGroups = selectedGroups;
    if (groupSource === "file" || groupSource === "paste") {
      const fileSnapshot = {
        ...(groupFile || { name: "Danh sách nhóm", size: 0, status: "valid" }),
        groups: activeGroups,
        validGroupsCount: activeGroups.length,
      };
      setGroupFile(fileSnapshot);
      writeGroupPostDraft(
        {
          ...(readGroupPostDraft(draftScope) || {}),
          groupSource,
          groupFile: fileSnapshot,
          selectedGroupKeys: activeGroups.map((group) => group.key),
        },
        draftScope,
      );
    }
    const hasPostContent = isMultiplePostContent
      ? splitPostContent(prompt).length > 0
      : hasGeneratedContent
        ? posts.some((post) =>
            String(post || "")
              .replace(/<[^>]*>/g, "")
              .trim(),
          )
        : Boolean(prompt.trim());
    const missingSteps = [];
    if (!trimmedCampaignName)
      missingSteps.push({
        step: 1,
        message: "nhập tên chiến dịch",
        target: "step-1-campaign",
      });
    if (!selectedAccounts.length)
      missingSteps.push({
        step: 2,
        message: "chọn ít nhất một tài khoản",
        target: "step-2-accounts",
      });
    if (!activeGroups.length)
      missingSteps.push({
        step: 4,
        message: "chọn ít nhất một nhóm",
        target: "step-4-group-source",
      });
    if (!hasPostContent && !selectedMediaCount)
      missingSteps.push({
        step: 6,
        message: `nhập nội dung hoặc chọn ảnh/video để ${actionLabel}`,
        target: "step-6-content",
      });
    if (
      scheduleEnabled &&
      (!scheduleTimes.length || scheduleTimes.some((time) => !time))
    )
      missingSteps.push({
        step: 7,
        message: "chọn đầy đủ khung giờ chạy",
        target: "step-7-posting",
      });
    if (missingSteps.length > 0) {
      const details = missingSteps
        .map((item) => `Bước ${item.step}: ${item.message}`)
        .join("; ");
      toast.warning(details, "VUI LÒNG BỔ SUNG CÁC BƯỚC CÒN THIẾU");
      document
        .getElementById(missingSteps[0].target)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (
      scheduleEnabled &&
      new Set(scheduleTimes).size !== scheduleTimes.length
    ) {
      toast.warning(
        "Mỗi khung giờ chỉ được chọn một lần.",
        "KHUNG GIỜ TRÙNG NHAU",
      );
      document
        .getElementById("step-7-posting")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    const today = localToday();
    const scheduleAt = scheduleEnabled
      ? scheduleTimes
          .map((time) => toScheduledIso(today, time))
          .filter(Boolean)
          .sort()
      : [];
    if (scheduleEnabled && scheduleAt.length !== scheduleTimes.length) {
      toast.warning("Khung giờ hẹn chưa hợp lệ.", "GIỜ HẸN CHƯA HỢP LỆ");
      document
        .getElementById("step-7-posting")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (scheduleAt.some((time) => new Date(time) <= new Date())) {
      toast.warning(
        "Có khung giờ đã qua trong hôm nay. Hãy chọn giờ muộn hơn.",
        "GIỜ HẸN CHƯA HỢP LỆ",
      );
      document
        .getElementById("step-7-posting")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (
      isComment &&
      commentRoutingMode !== "recent_first" &&
      (!Number.isInteger(Number(commentsPerGroup)) ||
        Number(commentsPerGroup) < 1 ||
        Number(commentsPerGroup) > 20)
    ) {
      toast.warning(
        "Số bài bình luận mỗi nhóm phải từ 1 đến 20.",
        "CẤU HÌNH CHƯA HỢP LỆ",
      );
      document
        .getElementById("step-8-comment-routing")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (
      isComment &&
      commentRoutingMode === "recent_first" &&
      (!Number.isInteger(Number(recentPostMinutes)) ||
        Number(recentPostMinutes) < 1 ||
        Number(recentPostMinutes) > 1440)
    ) {
      toast.warning(
        "Giới hạn tuổi bài viết phải từ 1 đến 1440 phút.",
        "CẤU HÌNH CHƯA HỢP LỆ",
      );
      document
        .getElementById("step-8-comment-routing")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (
      !Number.isInteger(Number(postPhaseMin)) ||
      Number(postPhaseMin) < 0 ||
      Number(postPhaseMin) > 3600 ||
      !Number.isInteger(Number(postPhaseMax)) ||
      Number(postPhaseMax) < Number(postPhaseMin) ||
      Number(postPhaseMax) > 3600 ||
      !Number.isInteger(Number(postFailureLimit)) ||
      Number(postFailureLimit) < 1 ||
      Number(postFailureLimit) > 20
    ) {
      toast.warning(
        "Bước 10: vui lòng kiểm tra lại thời gian giãn cách giữa các tài khoản và số lỗi bị chặn liên tiếp.",
        "CẤU HÌNH CHƯA HỢP LỆ",
      );
      document
        .getElementById(
          isComment ? "step-10-comment-safety" : "step-10-post-safety",
        )
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    try {
      normalizedSettings();
    } catch (error) {
      toast.warning(error.message, "CẤU HÌNH CHƯA HỢP LỆ");
      document
        .getElementById("step-3-settings")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    const delayMinValue = Number(delayMin);
    const delayMaxValue = Number(delayMax);
    const delayMinimum = delayUnit === "minutes" ? 1 : 10;
    const delayLimit = 60;
    if (
      !Number.isFinite(delayMinValue) ||
      !Number.isFinite(delayMaxValue) ||
      delayMinValue < delayMinimum ||
      delayMaxValue < delayMinValue ||
      delayMinValue > delayLimit ||
      delayMaxValue > delayLimit
    ) {
      toast.warning(
        `Bước 7: khoảng nghỉ phải từ ${delayMinimum} đến ${delayLimit} ${delayUnit === "minutes" ? "phút" : "giây"}, và giá trị 'Đến' không được nhỏ hơn giá trị 'Từ'.`,
        "CẤU HÌNH CHƯA HỢP LỆ",
      );
      document
        .getElementById("step-7-posting")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (!isComment && selectedAccounts.length > activeGroups.length) {
      toast.error(
        `Chưa đủ số lượng nhóm. Bạn đã chọn ${selectedAccounts.length} tài khoản nhưng chỉ có ${activeGroups.length} nhóm. Vui lòng chọn thêm nhóm hoặc giảm số tài khoản để số tài khoản không nhiều hơn số nhóm.`,
        "CHƯA ĐỦ SỐ LƯỢNG NHÓM",
      );
      const el = document.getElementById("step-4-group-source");
      if (el) el.scrollIntoView({ behavior: "smooth" });
      return;
    }
    const totalMediaCount =
      (savedMedia?.length || 0) + (mediaFiles?.length || 0);
    if (totalMediaCount > 0) {
      if (Number(maxMedia) > totalMediaCount) {
        toast.error(
          `Số lượng ảnh hoặc video tối đa mỗi bài (${maxMedia}) không được lớn hơn tổng số tệp đã chọn (${totalMediaCount}). Vui lòng điều chỉnh lại ở Bước 5!`,
          "LỖI CẤU HÌNH TỆP ĐÍNH KÈM",
        );
        const el = document.getElementById("step-5-media");
        if (el) el.scrollIntoView({ behavior: "smooth" });
        return;
      }
      if (Number(minMedia) > Number(maxMedia)) {
        toast.error(
          `Số lượng ảnh hoặc video tối thiểu (${minMedia}) không được lớn hơn số lượng tối đa (${maxMedia}) tại Bước 5.`,
          "LỖI CẤU HÌNH TỆP ĐÍNH KÈM",
        );
        const el = document.getElementById("step-5-media");
        if (el) el.scrollIntoView({ behavior: "smooth" });
        return;
      }
    }
    setRunState("starting");
    setCampaignProgress({
      status: "QUEUED",
      logs: [
        {
          time: new Date().toISOString().slice(0, 19),
          level: "INFO",
          message: `Đã nhận lệnh bắt đầu chiến dịch "${trimmedCampaignName}", đang chuẩn bị cấu hình...`,
        },
      ],
    });
    try {
      appendCampaignLog("INFO", "Đang kiểm tra và lưu cấu hình chiến dịch...");
      const saved = hasApiKey ? await handleSaveSettings(false, false) : true;
      if (!saved) throw new Error("Cấu hình chưa hợp lệ");
      appendCampaignLog(
        "SUCCESS",
        `Đã chuẩn bị ${selectedAccounts.length} tài khoản và nguồn nhóm.`,
      );
      let savedMediaPaths = [];
      const effectiveCampaignId =
        campaignId ||
        (typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `camp-${Date.now()}`);
      if (!campaignId) setCampaignId(effectiveCampaignId);
      if (mediaFiles.length > 0) {
        appendCampaignLog(
          "INFO",
          `Đang chuẩn bị ${mediaFiles.length} tệp ảnh hoặc video cho tiến trình chạy...`,
        );
        setSettingsFeedback({
          type: "info",
          message: `Đang chuẩn bị ${mediaFiles.length} tệp ảnh hoặc video...`,
        });
        const formData = new FormData();
        mediaFiles.forEach((file) => {
          formData.append("files", file);
        });
        const uploadRes = await uploadMediaMutation.mutateAsync({ formData, campaignId: effectiveCampaignId });
        if (uploadRes?.files?.length) {
          savedMediaPaths = uploadRes.files.map(
            (f) => f.path || f.relative_path || f.saved_name,
          );
          appendCampaignLog(
            "SUCCESS",
            `Đã chuẩn bị thành công ${savedMediaPaths.length} tệp ảnh hoặc video.`,
          );
        }
      }
      const finalPosts = isMultiplePostContent
        ? splitPostContent(prompt)
        : hasGeneratedContent
          ? posts.map((post) => post?.trim()).filter(Boolean)
          : [prompt.trim()];
      appendCampaignLog(
        "INFO",
        `Đang gửi chiến dịch ${selectedAccounts.length} tài khoản trên ${activeGroups.length} nhóm tới hệ thống xử lý...`,
      );
      const campaign = await runCampaignMutation.mutateAsync({
        campaign_id: effectiveCampaignId,
        search_keyword:
          groupSource === "search" ? groupSearch.trim() || null : null,
        name: trimmedCampaignName,
        description: campaignDescription || undefined,
        action_type: actionType,
        account_ids: selectedAccounts.map((account) => account.id),
        account_uids: selectedAccounts.map((account) => account.uid),
        groups: activeGroups,
        posts: finalPosts.filter(Boolean),
        media: [...savedMedia, ...savedMediaPaths],
        settings: {
          model,
          credential_id: apiSource.selectedId,
          threads: Number(threads),
          headless: browserMode === "hidden",
          rest_minutes: Number(restMinutes),
          delay_min: Math.round(
            Number(delayMin) * (delayUnit === "minutes" ? 60 : 1),
          ),
          delay_max: Math.round(
            Number(delayMax) * (delayUnit === "minutes" ? 60 : 1),
          ),
          delay_unit: delayUnit,
          delay_input_min: Number(delayMin),
          delay_input_max: Number(delayMax),
          min_media: totalMediaCount > 0 ? Number(minMedia) || 0 : 0,
          max_media: totalMediaCount > 0 ? Number(maxMedia) || 0 : 0,
          avoid_duplicate: false,
          shuffle_content: true,
          comments_per_group: isComment ? effectiveCommentsPerGroup : 1,
          ...(isComment
            ? {
                comment_routing_mode: commentRoutingMode,
                recent_post_minutes:
                  commentRoutingMode === "recent_first"
                    ? Number(recentPostMinutes)
                    : 30,
              }
            : { post_routing_mode: commentRoutingMode }),
          auto_like: isComment,
          ...(isComment
            ? {
                comment_phase_min: Number(postPhaseMin),
                comment_phase_max: Number(postPhaseMax),
                comment_failure_limit: Number(postFailureLimit),
                comment_warm_interaction: Boolean(postWarmInteraction),
                comment_transform_content: Boolean(postTransformContent),
              }
            : {
                post_phase_min: Number(postPhaseMin),
                post_phase_max: Number(postPhaseMax),
                post_failure_limit: Number(postFailureLimit),
                post_warm_interaction: Boolean(postWarmInteraction),
                post_transform_content: Boolean(postTransformContent),
              }),
          schedule_times: scheduleAt,
        },
      });
      setJobId(campaign.job_id);
      invalidateGroupResults();
      setCampaignId(campaign.campaign_id);
      setCampaignProgress(campaign);
      window.localStorage.setItem("fb-group-campaign-active", String(campaign.job_id));
      setRunState(
        campaign.status === "SCHEDULED"
          ? "pending"
          : campaign.status === "QUEUED"
            ? "starting"
            : "running",
      );
      draftUserEditedRef.current = false;
      setUnsavedChanges(false);
      sessionStorage.removeItem("fb_rerun_campaign");
      setIsRerun(false);
      void loadScheduledJobs();
      toast.success(
        campaign.status === "SCHEDULED"
          ? `Đã lên lịch chiến dịch ${actionLabel} nhóm thành công!`
          : `Đã khởi động chiến dịch ${actionLabel} nhóm thành công!`,
        campaign.status === "SCHEDULED" ? "ĐÃ LÊN LỊCH" : "BẮT ĐẦU CHIẾN DỊCH",
      );
    } catch (error) {
      appendCampaignLog(
        "ERROR",
        error.message || "Không thể bắt đầu chiến dịch",
      );
      setSettingsFeedback({
        type: "error",
        message: error.message || "Không thể bắt đầu chiến dịch",
      });
      setRunState("idle");
    }
  };
  const handleStop = async () => {
    if (!jobId) return;
    try {
      setRunState("stopping");
      const job = await stopCampaignMutation.mutateAsync(jobId);
      invalidateGroupResults();
      void loadScheduledJobs();
      setCampaignProgress(job);
      toast.info(
        "Hệ thống sẽ dừng sau thao tác Facebook hiện tại.",
        "ĐANG DỪNG",
      );
    } catch (error) {
      setSettingsFeedback({
        type: "error",
        message: error.message || "Không thể dừng chiến dịch",
      });
      setRunState("running");
    }
  };
  const handleTogglePause = async () => {
    if (!jobId || !["running", "paused"].includes(runState)) return;
    const wasPaused = runState === "paused";
    try {
      const job = await toggleCampaignMutation.mutateAsync({ jobId, resume: wasPaused });
      setCampaignProgress(job);
      setRunState(wasPaused ? "running" : "paused");
      toast.info(
        wasPaused ? "Đã tiếp tục chiến dịch." : "Đã tạm dừng chiến dịch.",
        wasPaused ? "TIẾP TỤC CHIẾN DỊCH" : "TẠM DỪNG CHIẾN DỊCH",
      );
    } catch (error) {
      setSettingsFeedback({
        type: "error",
        message: error.message || "Không thể cập nhật trạng thái chiến dịch",
      });
    }
  };
  const [savingDraft, setSavingDraft] = useState(false);
  const handleSaveDraft = async () => {
    setSavingDraft(true);
    try {
      const effectiveCampaignId =
        campaignId ||
        (typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `camp-${Date.now()}`);
      let uploadedMediaPaths = [];
      if (mediaFiles.length > 0) {
        const formData = new FormData();
        mediaFiles.forEach((file) => formData.append("files", file));
        const uploadRes = await uploadMediaMutation.mutateAsync({ formData, campaignId: effectiveCampaignId });
        uploadedMediaPaths = (uploadRes?.files || [])
          .map((file) => file.path || file.relative_path || file.saved_name)
          .filter(Boolean);
      }
      const finalPosts = isMultiplePostContent
        ? splitPostContent(prompt)
        : hasGeneratedContent
          ? posts.map((post) => post?.trim()).filter(Boolean)
          : [prompt.trim()];
      const totalMediaCount = savedMedia.length + mediaFiles.length;
      const scheduleAt = scheduleEnabled
        ? scheduleTimes
            .map((time) => toScheduledIso(localToday(), time))
            .filter(Boolean)
            .sort()
        : [];
      const runConfig = {
        campaign_id: effectiveCampaignId,
        search_keyword:
          groupSource === "search" ? groupSearch.trim() || null : null,
        name: campaignName.trim(),
        description: campaignDescription || undefined,
        action_type: actionType,
        account_ids: selectedAccounts.map((account) => account.id),
        account_uids: selectedAccounts.map((account) => account.uid),
        groups: selectedGroups,
        posts: finalPosts.filter(Boolean),
        media: [...savedMedia, ...uploadedMediaPaths],
        settings: {
          model,
          credential_id: apiSource.selectedId,
          threads: Number(threads),
          headless: browserMode === "hidden",
          rest_minutes: Number(restMinutes),
          delay_min: Math.round(
            Number(delayMin) * (delayUnit === "minutes" ? 60 : 1),
          ),
          delay_max: Math.round(
            Number(delayMax) * (delayUnit === "minutes" ? 60 : 1),
          ),
          delay_unit: delayUnit,
          delay_input_min: Number(delayMin),
          delay_input_max: Number(delayMax),
          min_media: totalMediaCount > 0 ? Number(minMedia) || 0 : 0,
          max_media: totalMediaCount > 0 ? Number(maxMedia) || 0 : 0,
          avoid_duplicate: false,
          shuffle_content: true,
          comments_per_group: isComment ? effectiveCommentsPerGroup : 1,
          ...(isComment
            ? {
                comment_routing_mode: commentRoutingMode,
                recent_post_minutes:
                  commentRoutingMode === "recent_first"
                    ? Number(recentPostMinutes)
                    : 30,
                comment_phase_min: Number(postPhaseMin),
                comment_phase_max: Number(postPhaseMax),
                comment_failure_limit: Number(postFailureLimit),
                comment_warm_interaction: Boolean(postWarmInteraction),
                comment_transform_content: Boolean(postTransformContent),
              }
            : {
                post_routing_mode: commentRoutingMode,
                post_phase_min: Number(postPhaseMin),
                post_phase_max: Number(postPhaseMax),
                post_failure_limit: Number(postFailureLimit),
                post_warm_interaction: Boolean(postWarmInteraction),
                post_transform_content: Boolean(postTransformContent),
              }),
          auto_like: isComment,
          schedule_times: scheduleAt,
        },
      };
      writeGroupPostDraft(readGroupPostDraft(draftScope) || {}, draftScope);
      await writeGroupPostDraftMedia(mediaFiles, draftScope);
      const draft = await saveDraftMutation.mutateAsync({
        campaign_id: effectiveCampaignId,
        name: campaignName.trim(),
        description: campaignDescription,
        action_type: actionType,
        config: runConfig,
      });
      setCampaignId(draft.campaign.id);
      if (uploadedMediaPaths.length) {
        setSavedMedia((current) => [...current, ...uploadedMediaPaths]);
        setMediaFiles([]);
      }
      draftUserEditedRef.current = false;
      draftBaselineRef.current = null;
      setUnsavedChanges(false);
      invalidateGroupResults();
      toast.success(
        "Đã lưu chiến dịch vào Quản lý chiến dịch.",
        "ĐÃ LƯU CHIẾN DỊCH",
      );
      return true;
    } catch (error) {
      toast.error(
        error?.message || "Không thể lưu chiến dịch",
        "LỖI LƯU CHIẾN DỊCH",
      );
      return false;
    } finally {
      setSavingDraft(false);
    }
  };
  const handleToggleSchedule = (checked) => {
    const nextEnabled = Boolean(checked);
    setScheduleEnabled(nextEnabled);
    if (!nextEnabled) return;
    const today = localToday();
    const hasValidFutureSlot =
      scheduleTimes.length > 0 &&
      scheduleTimes.every((t) => {
        const iso = toScheduledIso(today, t);
        return iso && new Date(iso) > new Date();
      });
    if (!hasValidFutureSlot) {
      setScheduleTimes([suggestTodayScheduleTime(10)]);
    }
  };
  const handleCancelScheduledJob = async (targetJobId) => {
    if (!targetJobId) return;
    setCancellingScheduledId(targetJobId);
    try {
      const stopped = await stopCampaignMutation.mutateAsync(targetJobId);
      if (targetJobId === jobId) {
        setCampaignProgress(stopped);
        setRunState("idle");
        setJobId(null);
        window.localStorage.removeItem("fb-group-campaign-active");
      }
      invalidateGroupResults();
      await loadScheduledJobs();
      toast.info("Đã hủy lịch hẹn chiến dịch.", "ĐÃ HỦY LỊCH");
    } catch (error) {
      toast.error(
        error?.message || "Không thể hủy lịch hẹn chiến dịch",
        "LỖI HỦY LỊCH",
      );
    } finally {
      setCancellingScheduledId(null);
    }
  };
  const openNewCampaign = async () => {
    const path = isComment ? "/groups/comment/new" : "/groups/post/new";
    await clearGroupPostDraft(`${isComment ? "comment" : "post"}-new`);
    window.localStorage.removeItem("fb-group-campaign-active");
    router.push(path);
  };
  const handleCreateAnother = async () => {
    if (draftUserEditedRef.current || lastUnsavedStateRef.current.dirty) {
      setCreateAnotherDialogOpen(true);
      return;
    }
    await openNewCampaign();
  };
  const handleConfirmCreateAnother = async () => {
    if (!campaignName.trim()) {
      toast.error(
        "Vui lòng nhập tên chiến dịch trước khi lưu bản nháp.",
        "CHƯA CÓ TÊN CHIẾN DỊCH",
      );
      return;
    }
    const saved = await handleSaveDraft();
    if (!saved) return;
    setCreateAnotherDialogOpen(false);
    await openNewCampaign();
  };
  const canStart = runState === "idle";
  const isCampaignActive = runState !== "idle";
  const markDraftUserEdit = () => {
    if (isCampaignActive) return;
    draftUserEditedRef.current = true;
  };
  const markDraftButtonEdit = (event) => {
    const button = event.target.closest("button, [role='button']");
    if (button && !button.hasAttribute("data-skip-draft-dirty"))
      markDraftUserEdit();
  };
  if (!draftReady) {
    return (
      <div className="space-y-3">
        <PageHeader
          heading={
            isComment
              ? "Bình luận vào nhóm Facebook"
              : "Đăng bài vào nhóm Facebook"
          }
          description={
            isComment
              ? "Tự động bình luận vào các bài viết trong nhóm Facebook theo từ khóa tìm kiếm, tệp danh sách hoặc đường dẫn có sẵn."
              : "Tự động tìm kiếm nhóm và đăng bài viết lên các nhóm Facebook theo từ khóa, tệp danh sách hoặc đường dẫn có sẵn."
          }
        />
        {[1, 2, 3].map((item) => (
          <div
            key={item}
            className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
          >
            <div className="flex items-center gap-3">
              <Skeleton className="size-7 rounded-full" />
              <div className="space-y-1.5">
                <Skeleton className="h-4 w-44" />
                <Skeleton className="h-3 w-72" />
              </div>
            </div>
            <Skeleton className="h-9 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div
      className="space-y-3"
      onClickCapture={markDraftButtonEdit}
      onChangeCapture={markDraftUserEdit}
      onInputCapture={markDraftUserEdit}
    >
      <PageHeader
        heading={
          freshCampaign
            ? isComment
              ? "Tạo chiến dịch bình luận mới"
              : "Tạo chiến dịch đăng bài mới"
            : isComment
              ? "Bình luận vào nhóm Facebook"
              : "Đăng bài vào nhóm Facebook"
        }
        action={
          freshCampaign ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => router.push("/groups/campaigns")}
            >
              Chiến dịch đã lưu
            </Button>
          ) : runState === "idle" ? (
            <Button
              type="button"
              variant="primary"
              onClick={handleCreateAnother}
              data-skip-draft-dirty
              className="h-8 rounded-md px-4 text-xs"
            >
              <Plus className="mr-2 size-4" /> Tạo chiến dịch mới
            </Button>
          ) : null
        }
        desc={
          freshCampaign
            ? "Cấu hình một chiến dịch riêng. Các chiến dịch đã chạy vẫn được lưu trong lịch sử."
            : isComment
              ? "Tự động bình luận vào các bài viết trong nhóm Facebook theo từ khóa tìm kiếm, tệp danh sách hoặc đường dẫn có sẵn."
              : "Tự động tìm kiếm nhóm và đăng bài viết lên các nhóm Facebook theo từ khóa, tệp danh sách hoặc đường dẫn có sẵn."
        }
      />
      <div
        inert={isCampaignActive}
        aria-disabled={isCampaignActive}
        className={`space-y-3 ${isCampaignActive ? "opacity-60" : ""}`}
      >
        <CampaignInfoSection
          campaignName={campaignName}
          setCampaignName={setCampaignName}
          campaignDescription={campaignDescription}
          setCampaignDescription={setCampaignDescription}
          campaignId={campaignId}
          isRerun={isRerun}
          stepNumber="1"
        />
        <div id="step-2-accounts" className="scroll-mt-6">
          <GroupAccountSection
            stepNumber="2"
            accounts={accounts}
            accountsLoading={accountsLoading}
            selectedAccountKeys={selectedAccountKeys}
            setSelectedAccountKeys={setSelectedAccountKeys}
            onRefreshAccounts={loadAccounts}
          />
        </div>
        <div id="step-3-settings" className="scroll-mt-6">
          <GroupSettingsSection
            stepNumber="3"
            apiSource={apiSource}
            threads={threads}
            setThreads={setThreads}
            browserMode={browserMode}
            setBrowserMode={setBrowserMode}
            selectedAccountCount={selectedAccountCount}
            settingsLoading={settingsLoading}
            settingsFeedback={settingsFeedback}
          />
        </div>
        <div id="step-4-group-source" className="scroll-mt-6">
          <GroupSourceSection
            key={`group-source-${formResetVersion}`}
            stepNumber="4"
            groupSource={groupSource}
            setGroupSource={setGroupSource}
            groupFile={groupFile}
            setGroupFile={setGroupFile}
            groupSearch={groupSearch}
            setGroupSearch={setGroupSearch}
            groupFilter={groupFilter}
            setGroupFilter={setGroupFilter}
            selectedGroupKeys={selectedGroupKeys}
            setSelectedGroupKeys={setSelectedGroupKeys}
            customGroups={customGroups}
            setCustomGroups={setCustomGroups}
            selectedAccountKeys={selectedAccountKeys}
            accounts={accounts}
            isLocked={false}
          />
        </div>
        <div id="step-5-media" className="scroll-mt-6">
          <GroupMediaSection
            key={`group-media-${formResetVersion}`}
            stepNumber="5"
            mediaFiles={mediaFiles}
            setMediaFiles={setMediaFiles}
            savedMedia={savedMedia}
            setSavedMedia={setSavedMedia}
            minMedia={minMedia}
            setMinMedia={setMinMedia}
            maxMedia={maxMedia}
            setMaxMedia={handleMaxMediaChange}
            isLocked={false}
            campaignId={campaignId}
            onCampaignIdGenerated={setCampaignId}
            isComment={isComment}
          />
        </div>
        <div id="step-6-content" className="scroll-mt-6">
          <GroupContentSection
            key={`group-content-${formResetVersion}`}
            contentType={isComment ? "comment" : "post"}
            stepNumber="6"
            prompt={prompt}
            setPrompt={setPrompt}
            aiCount={aiCount}
            setAiCount={setAiCount}
            posts={posts}
            setPosts={setPosts}
            activePost={activePost}
            setActivePost={setActivePost}
            isGenerating={isGenerating}
            hasGeneratedContent={hasGeneratedContent}
            setHasGeneratedContent={setHasGeneratedContent}
            onGeneratePosts={generatePosts}
            onCancelPostGeneration={cancelPostGeneration}
            isLocked={false}
            editorRef={editorRef}
          />
        </div>
        <div id="step-7-posting" className="scroll-mt-6">
          <GroupPostingSettingsSection
            contentType={isComment ? "comment" : "post"}
            stepNumber="7"
            scheduleEnabled={scheduleEnabled}
            setScheduleEnabled={setScheduleEnabled}
            onToggleSchedule={handleToggleSchedule}
            delayMin={delayMin}
            setDelayMin={setDelayMin}
            delayMax={delayMax}
            setDelayMax={setDelayMax}
            delayUnit={delayUnit}
            setDelayUnit={setDelayUnit}
            scheduleTimes={scheduleTimes}
            setScheduleTimes={setScheduleTimes}
            commentsPerGroup={commentsPerGroup}
            setCommentsPerGroup={setCommentsPerGroup}
            showCommentLimit={false}
            selectedAccountCount={selectedAccountCount}
            activeGroupsCount={activeGroupsCount}
            scheduledJobs={scheduledJobs}
            onCancelScheduledJob={handleCancelScheduledJob}
            cancellingScheduledId={cancellingScheduledId}
            isLocked={isCampaignActive}
          />
        </div>
      </div>
      <div id="step-8-comment-routing" className="scroll-mt-6">
        <GroupCommentRoutingSection
          contentType={isComment ? "comment" : "post"}
          stepNumber="8"
          routingMode={commentRoutingMode}
          setRoutingMode={setCommentRoutingMode}
          commentsPerGroup={commentsPerGroup}
          setCommentsPerGroup={setCommentsPerGroup}
          recentPostMinutes={recentPostMinutes}
          setRecentPostMinutes={setRecentPostMinutes}
          showCommentLimit={isComment}
          isLocked={isCampaignActive}
        />
      </div>
      <div id="step-9-summary" className="scroll-mt-6">
        <GroupSummarySection
          contentType={isComment ? "comment" : "post"}
          stepNumber="9"
          campaignName={campaignName}
          selectedAccountsCount={selectedAccounts.length}
          liveAccountsCount={liveAccountsCount}
          totalPlanned={totalPlanned}
          hasApiKey={hasApiKey}
          modelDisplayName={modelDisplayName}
          postsCount={generatedCount}
          commentsPerGroup={effectiveCommentsPerGroup}
          commentRoutingMode={commentRoutingMode}
          recentPostMinutes={recentPostMinutes}
          groupSource={groupSource}
          groupSearch={groupSearch}
          groupFileName={groupFile?.name}
          activeGroupsCount={activeGroupsCount}
          mediaFilesCount={
            (savedMedia?.length || 0) + (mediaFiles?.length || 0)
          }
          minMedia={minMedia}
          maxMedia={maxMedia}
          threads={threads}
          browserMode={browserMode}
          delayMin={delayMin}
          delayMax={delayMax}
          delayUnit={delayUnit}
          scheduleEnabled={scheduleEnabled}
          scheduleDate={localToday()}
          scheduleTimes={scheduleTimes}
        />
      </div>
      <div
        id={isComment ? "step-10-comment-safety" : "step-10-post-safety"}
        className="scroll-mt-6"
      >
        <GroupPostSafetySection
          stepNumber="10"
          phaseMin={postPhaseMin}
          setPhaseMin={setPostPhaseMin}
          phaseMax={postPhaseMax}
          setPhaseMax={setPostPhaseMax}
          failureLimit={postFailureLimit}
          setFailureLimit={setPostFailureLimit}
          warmInteraction={postWarmInteraction}
          setWarmInteraction={setPostWarmInteraction}
          transformContent={postTransformContent}
          setTransformContent={setPostTransformContent}
          isLocked={isCampaignActive}
          actionType={actionType}
        />
      </div>
      <div id="step-11-progress" className="scroll-mt-6">
        <GroupProgressSection
          stepNumber="11"
          runState={runState}
          campaignProgress={campaignProgress}
          onClearLogs={() =>
            setCampaignProgress((current) =>
              current ? { ...current, logs: [] } : current,
            )
          }
        />
      </div>
      <GroupActionBar
        contentType={isComment ? "comment" : "post"}
        runState={runState}
        canStart={canStart}
        onStart={handleStart}
        onStop={handleStop}
        onPause={handleTogglePause}
        onSave={handleSaveDraft}
        isSaving={savingDraft}
        isPaused={runState === "paused"}
        onCreateAnother={handleCreateAnother}
      />
      <ConfirmDialog
        isOpen={createAnotherDialogOpen}
        onClose={() => setCreateAnotherDialogOpen(false)}
        onConfirm={handleConfirmCreateAnother}
        title="Lưu chiến dịch hiện tại thành bản nháp?"
        description={`Chiến dịch${campaignName.trim() ? ` “${campaignName.trim()}”` : " này"} sẽ được lưu trong Quản lý chiến dịch với trạng thái Bản nháp. Sau đó ứng dụng sẽ mở biểu mẫu tạo chiến dịch mới để bạn tiếp tục.`}
        confirmText="Lưu bản nháp & tạo mới"
        cancelText="Ở lại chỉnh sửa"
        variant="primary"
        loading={savingDraft}
        confirmDisabled={!campaignName.trim()}
      />
    </div>
  );
}
