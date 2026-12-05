"use client";
import React from "react";
import {
  Info,
  FolderPlus,
  Users,
  ListFilter,
  Sparkles,
  Search,
  ImageIcon,
  RefreshCw,
  Clock3,
  CalendarDays,
} from "lucide-react";
import { Tooltip as SharedTooltip } from "@/components/ui/tooltip";
const Tooltip = SharedTooltip as any;
import { SectionCard } from "../common";
import { COMMENT_ROUTING_MODES } from "./GroupCommentRoutingSection";
export default function GroupSummarySection({
  campaignName,
  selectedAccountsCount = 0,
  liveAccountsCount = 0,
  totalPlanned = 0,
  hasApiKey = false,
  modelDisplayName = "",
  postsCount = 0,
  commentsPerGroup = 1,
  commentRoutingMode = "balanced_rotation",
  recentPostMinutes = "30",
  groupSource = "search",
  groupSearch = "",
  groupFileName = "",
  activeGroupsCount = 0,
  mediaFilesCount = 0,
  minMedia = "0",
  maxMedia = "0",
  threads = "1",
  browserMode = "visible",
  delayMin = "30",
  delayMax = "60",
  delayUnit = "seconds",
  restMinutes = "10",
  scheduleEnabled = false,
  scheduleDate = "",
  scheduleTimes = [],
  stepNumber = "8",
  contentType = "post",
}) {
  const isComment = contentType === "comment";
  const itemLabel = isComment ? "bình luận" : "bài";
  const summaryItems = [
    [
      <FolderPlus key="camp" className="size-3.5" />,
      "Chiến dịch",
      campaignName ? campaignName : "Chưa đặt tên",
    ],
    [
      <Users key="a" className="size-3.5" />,
      "Tài khoản",
      selectedAccountsCount
        ? `${selectedAccountsCount} tài khoản đã chọn${liveAccountsCount > 0 ? ` (${liveAccountsCount} đang hoạt động)` : ""}`
        : "Chưa chọn tài khoản",
    ],
    [
      <ListFilter key="b" className="size-3.5" />,
      `Lượt ${itemLabel}`,
      isComment
        ? `Tối đa ${totalPlanned} lượt bình luận${commentRoutingMode === "shared_dedupe" ? " cho toàn bộ tài khoản" : " theo nhóm và khung giờ"}`
        : `${totalPlanned} lượt ${itemLabel} theo nhóm và khung giờ đã chọn`,
    ],
    [
      <Sparkles key="c" className="size-3.5" />,
      "Trí tuệ nhân tạo",
      hasApiKey ? `Đã kết nối (${modelDisplayName})` : "Chưa chọn (chỉ cần khi viết bài tự động)",
    ],
    [
      <Sparkles key="d" className="size-3.5" />,
      isComment ? "Nội dung bình luận" : "Nội dung bài viết",
      postsCount ? `${postsCount} nội dung` : mediaFilesCount ? "Chỉ gửi ảnh hoặc video" : "Chưa có nội dung",
    ],
    ...(isComment ? [
      [<RefreshCw key="routing" className="size-3.5" />, "Cách phân bổ nhóm", COMMENT_ROUTING_MODES.find((mode) => mode.id === commentRoutingMode)?.title || COMMENT_ROUTING_MODES[0].title],
      [<ListFilter key="count" className="size-3.5" />, "Số bài mỗi nhóm", `${commentsPerGroup} bài mỗi nhóm${commentRoutingMode === "shared_dedupe" ? " cho từng tài khoản" : ""} trong một khung giờ`],
      ...(commentRoutingMode === "recent_first" ? [[<Clock3 key="recent" className="size-3.5" />, "Thời gian bài viết", `Trong vòng ${recentPostMinutes} phút gần đây`]] : []),
    ] : []),
    [
      <Search key="e" className="size-3.5" />,
      "Nguồn nhóm",
      groupSource === "search"
        ? (groupSearch ? `Từ khóa "${groupSearch}" (${activeGroupsCount} nhóm)` : `Tìm theo từ khóa (${activeGroupsCount} nhóm)`)
        : groupSource === "paste"
          ? `Dán đường dẫn (${activeGroupsCount} nhóm)`
          : (groupFileName ? `${groupFileName} (${activeGroupsCount} nhóm)` : `Nhập từ tệp (${activeGroupsCount} nhóm)`),
    ],
    [
      <ImageIcon key="f" className="size-3.5" />,
      "Ảnh và video đính kèm",
      mediaFilesCount
        ? `${mediaFilesCount} tệp đã chọn (từ ${minMedia} đến ${maxMedia} tệp mỗi lượt ${itemLabel})`
        : "Chỉ đăng chữ",
    ],
    [<RefreshCw key="g" className="size-3.5" />, "Số luồng chạy", `${threads} luồng đồng thời · ${browserMode === "hidden" ? "Ẩn trình duyệt" : "Mở trình duyệt"}`],
    [
      <Clock3 key="h" className="size-3.5" />,
      `Giãn cách ${isComment ? "bình luận" : "đăng bài"}`,
      `${delayMin} – ${delayMax} ${delayUnit === "minutes" ? "phút" : "giây"}`,
    ],
    [
      <CalendarDays key="j" className="size-3.5" />,
      "Hẹn giờ chạy",
      scheduleEnabled
        ? `${/^\d{4}-\d{2}-\d{2}$/.test(scheduleDate || "") ? scheduleDate.split("-").reverse().join("/") : scheduleDate} · ${scheduleTimes.filter(Boolean).sort().join(", ") || "Chưa chọn giờ"}`
        : "Đã tắt",
    ],
  ];
  const safetyTooltip = (
    <div className="space-y-2.5 text-left">
      <p className="flex items-center gap-1.5 border-b border-slate-200 pb-2 text-base font-semibold text-slate-800">
        <Info className="size-3.5 text-primary" />
        Lưu ý trước khi chạy
      </p>
      <p className="text-sm text-slate-600">Kết nối trí tuệ nhân tạo chỉ cần khi bạn muốn hệ thống tự soạn bài. Nếu tự nhập chữ, bạn có thể bỏ qua bước chọn kết nối.</p>
      <p className="text-sm text-slate-600">Số tài khoản chạy song song tối đa phụ thuộc vào số tài khoản đã chọn và không vượt quá 10.</p>
      <p className="text-sm text-slate-600">Hãy kiểm tra lại danh sách tài khoản, nhóm, nội dung và thời gian nghỉ trước khi bấm bắt đầu.</p>
      <p className="text-sm text-slate-600">Khi bật hẹn giờ, chiến dịch sẽ tự chạy đúng vào từng khung giờ bạn đã chọn trong hôm nay.</p>
    </div>
  );
  return (
    <SectionCard
      number={stepNumber}
      title="Tóm tắt cấu hình chiến dịch"
      description="Kiểm tra nhanh toàn bộ thiết lập trước khi bấm bắt đầu."
      className="relative z-20 !overflow-visible"
      aside={(
        <Tooltip
          content={safetyTooltip}
          position="bottom"
          align="right"
          variant="light"
          containerClassName="inline-flex items-center"
          className="max-w-[270px] bg-slate-50 p-4 text-[11px] text-slate-600 shadow-xl"
        >
          <button
            type="button"
            aria-label="Xem lưu ý cấu hình"
            className="inline-flex rounded-full text-primary transition-colors hover:text-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40"
          >
            <Info size={20} />
          </button>
        </Tooltip>
      )}
    >
      <div className="grid gap-x-6 gap-y-3 text-sm lg:grid-cols-2">
        {summaryItems.map(([icon, label, value]) => (
          <div key={label} className="grid min-w-0 items-start gap-x-4 gap-y-1 border-b border-slate-100 pb-2.5 sm:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
            <span className="flex min-w-0 items-center gap-2 text-slate-500 [&>svg]:shrink-0">
              {icon}
              {label}
            </span>
            <strong
              className={`min-w-0 max-w-full break-words text-left font-semibold sm:text-right ${
                value?.startsWith?.("Đã kết nối") || (label === "Hẹn giờ chạy" && scheduleEnabled)
                  ? "text-emerald-600"
                  : value === "Chưa cấu hình" || value === "Chưa chọn tài khoản"
                    ? "text-amber-600"
                    : "text-slate-700"
              }`}
            >
              {value}
            </strong>
          </div>
        ))}
      </div>
    </SectionCard>
  );
}
