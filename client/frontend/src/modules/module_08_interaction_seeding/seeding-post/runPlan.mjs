export const CHROME_THREADS = 2;
export const CHROME_OPEN_S = 25;
export const ACTION_S = 10;
export const DISTRIBUTION_ALL = "all";
export const DISTRIBUTION_ROTATION = "rotation";
export const DEFAULT_POSTS_PER_ACCOUNT = 50;
export const MAX_POSTS_PER_ACCOUNT = 5000;
export function clampPerAccount(value) {
  const n = Math.floor(Number(value));
  if (!Number.isFinite(n) || n < 1) return DEFAULT_POSTS_PER_ACCOUNT;
  return Math.min(MAX_POSTS_PER_ACCOUNT, n);
}
export function rotationPlan({ accountCount, targetCount, perAccount }) {
  const acc = Math.max(0, Math.floor(Number(accountCount) || 0));
  const posts = Math.max(0, Math.floor(Number(targetCount) || 0));
  const per = clampPerAccount(perAccount);
  const blocks = acc && posts ? Math.ceil(posts / per) : 0;
  const accounts = Array.from({ length: acc }, (_, index) => ({ index, posts: 0, blocks: 0, ranges: [] }));
  for (let b = 0; b < blocks; b += 1) {
    const row = accounts[b % acc];
    const from = b * per + 1;
    const to = Math.min(posts, (b + 1) * per);
    row.posts += to - from + 1;
    row.blocks += 1;
    row.ranges.push([from, to]);
  }
  return { perAccount: per, blocks, activeAccounts: accounts.filter((a) => a.posts > 0).length, accounts };
}
export function sharePerPostRange(accountCount, targetCount) {
  if (targetCount <= 1) return [accountCount, accountCount];
  if (accountCount > 0 && accountCount < targetCount) return [1, 1];
  return [
    Math.max(1, Math.floor((4 * accountCount) / (5 * targetCount))),
    Math.ceil((6 * accountCount) / (5 * targetCount)),
  ];
}
export function planTotals({ accountCount, commentsPerPost = accountCount, targetCount, doLike, doComment, doShare, mode = DISTRIBUTION_ALL }) {
  const acc = Math.max(0, Number(accountCount) || 0);
  const posts = Math.max(0, Number(targetCount) || 0);
  if (mode === DISTRIBUTION_ROTATION) {
    const one = acc > 0 ? 1 : 0;
    const react = doLike ? one : 0;
    const comment = doComment ? Math.min(acc, Math.max(0, Number(commentsPerPost) || 0)) : 0;
    const share = doShare ? acc : 0;
    return {
      react,
      comment,
      shareMin: share,
      shareMax: share,
      totalReacts: posts * react,
      totalComments: posts * comment,
      totalShares: posts * share,
      total: posts * (react + comment + share),
    };
  }
  const react = doLike ? acc : 0;
  const comment = doComment ? Math.min(acc, Math.max(0, Number(commentsPerPost) || 0)) : 0;
  const [shareMin, shareMax] = doShare && acc > 0 ? [acc, acc] : [0, 0];
  const totalReacts = posts * react;
  const totalComments = posts * comment;
  const totalShares = posts * (doShare ? acc : 0);
  return {
    react,
    comment,
    shareMin,
    shareMax,
    totalReacts,
    totalComments,
    totalShares,
    total: totalReacts + totalComments + totalShares,
  };
}
export function estimateSeconds({
  accountCount,
  targetCount,
  delayMin,
  delayMax,
  totals,
  threads = CHROME_THREADS,
  spreadHours = 0,
  mode = DISTRIBUTION_ALL,
  perAccount = DEFAULT_POSTS_PER_ACCOUNT,
}) {
  const acc = Math.max(0, Number(accountCount) || 0);
  const posts = Math.max(0, Number(targetCount) || 0);
  if (!acc || !posts || !totals?.total) return 0;
  if (Number(spreadHours) > 0) return Math.round(Number(spreadHours) * 3600);
  const lanes = Math.max(1, Math.min(5, Number(threads) || CHROME_THREADS));
  const avgDelay = (Math.max(0, Number(delayMin) || 0) + Math.max(0, Number(delayMax) || 0)) / 2;
  if (mode === DISTRIBUTION_ROTATION) {
    const plan = rotationPlan({ accountCount: acc, targetCount: posts, perAccount });
    const actionsPerPost = totals.total / posts;
    const postsPerBlock = posts / plan.blocks;
    const postSeconds = actionsPerPost * ACTION_S + Math.max(0, actionsPerPost - 1) * avgDelay;
    const blockSeconds = CHROME_OPEN_S + postsPerBlock * postSeconds + Math.max(0, postsPerBlock - 1) * avgDelay;
    const parallel = Math.max(1, Math.min(lanes, plan.activeAccounts));
    return Math.round(Math.ceil(plan.blocks / parallel) * blockSeconds);
  }
  const busyNicks = Math.min(acc, Math.max(1, totals.react || 0, totals.comment || 0, totals.shareMax || 0));
  const tasksPerNick = totals.total / posts / busyNicks;
  const nickSeconds = CHROME_OPEN_S + tasksPerNick * ACTION_S + Math.max(0, tasksPerNick - 1) * avgDelay;
  const postSeconds = Math.ceil(busyNicks / lanes) * nickSeconds;
  return Math.round(posts * postSeconds + Math.max(0, posts - 1) * avgDelay);
}
export function formatDuration(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 60) return `~${s} giây`;
  const minutes = Math.round(s / 60);
  if (minutes < 60) return `~${minutes} phút`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return rest ? `~${hours} giờ ${rest} phút` : `~${hours} giờ`;
  const days = Math.floor(hours / 24);
  const h = hours % 24;
  return h ? `~${days} ngày ${h} giờ` : `~${days} ngày`;
}
export function preRunChecks({
  targetCount,
  doLike,
  doComment,
  doShare,
  reactionCount,
  commentCount,
  accountCount,
  liveAccounts,
  delayMin,
  delayMax,
  fetchRunning,
  otherRunningLabel,
  scheduleMissing = false,
  mode = DISTRIBUTION_ALL,
  perAccount = DEFAULT_POSTS_PER_ACCOUNT,
}) {
  const checks = [];
  checks.push(
    targetCount > 0
      ? { key: "targets", ok: true, text: `Đã có ${targetCount.toLocaleString("vi-VN")} bài viết sẽ seeding` }
      : { key: "targets", ok: false, text: "Chưa có bài viết nào trong danh sách seeding" },
  );
  if (!doLike && !doComment && !doShare) {
    checks.push({ key: "actions", ok: false, text: "Chưa chọn loại tương tác (cảm xúc, bình luận hoặc chia sẻ)" });
  }
  if (doLike && !reactionCount) checks.push({ key: "reactions", ok: false, text: "Chưa chọn cảm xúc Facebook nào" });
  if (doComment && !commentCount) {
    checks.push({ key: "comments", ok: false, text: "Chưa có câu bình luận mẫu" });
  }
  if (scheduleMissing) checks.push({ key: "schedule", ok: false, text: "Chưa chọn giờ hẹn chạy (hoặc giờ hẹn đã qua)" });
  if (!liveAccounts) {
    checks.push({ key: "accounts", ok: false, text: "Không có tài khoản Live + đã đăng nhập" });
  } else if (!accountCount) {
    checks.push({ key: "accounts", ok: false, text: "Chưa chọn tài khoản chạy" });
  } else {
    checks.push({ key: "accounts", ok: true, text: `Dùng ${accountCount} / ${liveAccounts} tài khoản khả dụng` });
  }
  if (mode === DISTRIBUTION_ROTATION) {
    const n = Number(perAccount);
    if (!Number.isInteger(n) || n < 1 || n > MAX_POSTS_PER_ACCOUNT) {
      checks.push({ key: "perAccount", ok: false, text: `Số bài mỗi tài khoản phải từ 1 đến ${MAX_POSTS_PER_ACCOUNT.toLocaleString("vi-VN")}` });
    }
  }
  const lo = Number(delayMin);
  const hi = Number(delayMax);
  if (!lo || !hi || hi <= lo || hi > 3600) {
    checks.push({ key: "delay", ok: false, text: "Thời gian nghỉ không hợp lệ (tối đa phải lớn hơn tối thiểu, ≤ 3600 giây)" });
  }
  if (fetchRunning) checks.push({ key: "fetch", ok: false, text: "Đang lấy bài viết từ page — dừng lấy bài trước khi chạy" });
  if (otherRunningLabel) checks.push({ key: "other", ok: false, text: `Đang chạy seeding ${otherRunningLabel} ở trang khác` });
  return checks;
}