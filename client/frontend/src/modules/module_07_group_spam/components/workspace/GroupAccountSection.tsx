import React, { useState, useMemo, useRef, useEffect } from "react";
import Link from "next/link";
import {
  Search,
  Check,
  RefreshCw,
  Users,
  Plus,
  MousePointerClick,
} from "lucide-react";
import { Avatar as SharedAvatar, AvatarFallback as SharedAvatarFallback, AvatarImage as SharedAvatarImage } from "@/components/ui/avatar";
import { Button as SharedButton } from "@/components/ui/button";
import { Checkbox as SharedCheckbox } from "@/components/ui/checkbox";
import { Input as SharedInput } from "@/components/ui/input";
import { Skeleton as SharedSkeleton } from "@/components/ui/skeleton";
import { Table as SharedTable, TableBody as SharedTableBody, TableCell as SharedTableCell, TableHead as SharedTableHead, TableHeader as SharedTableHeader, TableRow as SharedTableRow } from "@/components/ui/table";
const Avatar = SharedAvatar as any;
const AvatarFallback = SharedAvatarFallback as any;
const AvatarImage = SharedAvatarImage as any;
const Button = SharedButton as any;
const Checkbox = SharedCheckbox as any;
const Input = SharedInput as any;
const Skeleton = SharedSkeleton as any;
const Table = SharedTable as any;
const TableBody = SharedTableBody as any;
const TableCell = SharedTableCell as any;
const TableHead = SharedTableHead as any;
const TableHeader = SharedTableHeader as any;
const TableRow = SharedTableRow as any;





import { SectionCard, initialsOf } from "../common";
import { attachDragSelection } from "./drag-selection";
export default function GroupAccountSection({
  accounts = [],
  accountsLoading = false,
  selectedAccountKeys = [],
  setSelectedAccountKeys,
  onRefreshAccounts,
  stepNumber = "2",
}) {
  const effectiveAccounts = useMemo(() => accounts || [], [accounts]);
  const isEligible = (account) =>
    String(account?.status || "").toLowerCase() === "live" &&
    String(account?.login_status || "").toLowerCase() === "logged_in";
  const [accountSearch, setAccountSearch] = useState("");
  const filteredAccounts = useMemo(() => {
    const query = accountSearch.trim().toLowerCase();
    if (!query) return effectiveAccounts;
    return effectiveAccounts.filter((account) =>
      `${account.name || ""} ${account.uid || ""} ${account.email || ""}`
        .toLowerCase()
        .includes(query),
    );
  }, [accountSearch, effectiveAccounts]);
  const displayedAccounts = useMemo(
    () =>
      filteredAccounts.filter(
        (account) =>
          String(account.login_status || "").toLowerCase() === "logged_in",
      ),
    [filteredAccounts],
  );
  const eligibleDisplayedAccounts = displayedAccounts.filter(isEligible);
  const allDisplayedSelected =
    eligibleDisplayedAccounts.length > 0 &&
    eligibleDisplayedAccounts.every((account) =>
      selectedAccountKeys.includes(account.key),
    );
  const tableContainerRef = useRef(null);
  const rowsRef = useRef(filteredAccounts);
  const selectedKeysRef = useRef(selectedAccountKeys);
  useEffect(() => {
    rowsRef.current = filteredAccounts;
    selectedKeysRef.current = selectedAccountKeys;
  }, [filteredAccounts, selectedAccountKeys]);
  useEffect(() => {
    if (!effectiveAccounts.length) return;
    const eligibleKeys = new Set(
      effectiveAccounts.filter(isEligible).map((account) => account.key),
    );
    setSelectedAccountKeys((current) =>
      current.filter((key) => eligibleKeys.has(key)),
    );
  }, [effectiveAccounts, setSelectedAccountKeys]);
  useEffect(() => {
    if (!tableContainerRef.current) return;
    return attachDragSelection(tableContainerRef.current, {
      getVisibleKeys: () =>
        rowsRef.current.filter(isEligible).map((row) => row.key),
      getSelectedKeys: () => selectedKeysRef.current,
      onSelectionChange: (keys) => {
        selectedKeysRef.current = keys;
        setSelectedAccountKeys(keys);
      },
      disabled: accountsLoading,
    });
  }, [accountsLoading, setSelectedAccountKeys]);
  const toggleAccount = (key, checked) => {
    const account = effectiveAccounts.find((item) => item.key === key);
    if (!account || !isEligible(account)) return;
    setSelectedAccountKeys((current) =>
      checked
        ? [...new Set([...current, key])]
        : current.filter((item) => item !== key),
    );
  };
  const handleRowClick = (accountKey, event) => {
    if (
      event.target.closest(
        "button, input, select, textarea, a, [role='button']",
      )
    )
      return;
    const isCurrentlySelected = selectedAccountKeys.includes(accountKey);
    toggleAccount(accountKey, !isCurrentlySelected);
  };
  const handleSelectAll = () => {
    const visibleKeys = new Set(
      eligibleDisplayedAccounts.map((account) => account.key),
    );
    setSelectedAccountKeys((current) =>
      allDisplayedSelected
        ? current.filter((key) => !visibleKeys.has(key))
        : [...new Set([...current, ...visibleKeys])],
    );
  };
  const handleRefresh = () => {
    setAccountSearch("");
    if (onRefreshAccounts) onRefreshAccounts();
  };
  return (
    <SectionCard
      number={stepNumber}
      title="Chọn tài khoản Facebook"
      description="Chọn các tài khoản Facebook đang hoạt động và đã đăng nhập để tham gia chạy chiến dịch."
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative min-w-0 basis-full flex-1 sm:basis-0">
          <Search className="absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
          <Input
            value={accountSearch}
            onChange={(event) => setAccountSearch(event.target.value)}
            placeholder="Tìm kiếm theo tên, mã tài khoản hoặc thư điện tử..."
            aria-label="Tìm tài khoản theo mã tài khoản, tên hoặc thư điện tử"
            className="pl-9 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500 text-xs"
          />
        </div>
        <Button
          type="button"
          variant="outline"
          onClick={handleSelectAll}
          disabled={accountsLoading || eligibleDisplayedAccounts.length === 0}
          className="cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 "
        >
          <Check className="mr-1.5 size-3.5" />{" "}
          {allDisplayedSelected ? "Bỏ chọn tất cả" : "Chọn tất cả"}
        </Button>

        <Button
          type="button"
          variant="primary"
          onClick={handleRefresh}
          disabled={accountsLoading}
        >
          <RefreshCw
            className={`mr-1.5 size-3.5 ${accountsLoading ? "animate-spin" : ""}`}
          />{" "}
          Làm mới
        </Button>
      </div>
      <div
        ref={tableContainerRef}
        className="max-h-[360px] overflow-auto select-none"
      >
        <Table className="w-full min-w-[650px] text-left text-xs select-none">
          <TableHeader className="sticky top-0 z-10 bg-slate-50 text-slate-500 shadow-xs">
            <TableRow className="border-b border-slate-200 text-xs hover:bg-slate-50">
              <TableHead className="w-12 px-4 py-3">
                <Checkbox
                  checked={allDisplayedSelected}
                  disabled={
                    accountsLoading || eligibleDisplayedAccounts.length === 0
                  }
                  aria-label={
                    allDisplayedSelected
                      ? "Bỏ chọn tất cả tài khoản đang hiển thị"
                      : "Chọn tất cả tài khoản đang hiển thị"
                  }
                  onCheckedChange={handleSelectAll}
                />
              </TableHead>
              <TableHead className="px-3 py-3 font-semibold normal-case tracking-normal">
                Tài khoản Facebook
              </TableHead>
              <TableHead className="px-3 py-3 font-semibold normal-case tracking-normal">
                Mã tài khoản
              </TableHead>
              <TableHead className="px-3 py-3 font-semibold normal-case tracking-normal">
                Trạng thái tài khoản
              </TableHead>
              <TableHead className="px-3 py-3 font-semibold normal-case tracking-normal">
                Trạng thái đăng nhập
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody className="divide-y divide-slate-100">
            {displayedAccounts.map((account, _) => {
              const selected = selectedAccountKeys.includes(account.key);
              const eligible = isEligible(account);
              const loggedIn =
                String(account.login_status || "").toLowerCase() ===
                "logged_in";
              return (
                <TableRow
                  key={account.key}
                  data-account-key={account.key}
                  onClick={(e) => eligible && handleRowClick(account.key, e)}
                  className={`${eligible ? "cursor-pointer" : "cursor-not-allowed opacity-50"} transition-colors select-none ${
                    selected
                      ? "bg-blue-50/70 hover:bg-blue-100/60"
                      : "bg-white hover:bg-slate-50"
                  } text-xs`}
                >
                  <TableCell className="px-4 py-2.5">
                    <Checkbox
                      checked={selected}
                      disabled={!eligible}
                      aria-label={`Chọn tài khoản ${account.name || account.uid}`}
                      onCheckedChange={(checked) =>
                        toggleAccount(account.key, checked)
                      }
                    />
                  </TableCell>
                  <TableCell className="px-3 py-2.5">
                    <div className="flex items-center gap-2.5">
                      <Avatar className="size-8 border-0">
                        {(account.avatar_url || account.avatar) && (
                          <AvatarImage
                            src={account.avatar_url || account.avatar}
                            alt={account.name || "Facebook"}
                          />
                        )}
                        <AvatarFallback className="bg-blue-100 text-blue-700">
                          {initialsOf(account.name)}
                        </AvatarFallback>
                      </Avatar>
                      <div>
                        <p className="font-semibold text-slate-700 text-sm">
                          {account.name}
                        </p>
                        <p className="text-xs text-slate-400">
                          {account.email || "Chưa có thư điện tử"}
                        </p>
                      </div>
                    </div>
                  </TableCell>

                  {/* UID tài khoản */}
                  <TableCell className="px-3 py-2.5  text-slate-700 text-xs">
                    {account.uid}
                  </TableCell>

                  {/* Trạng thái tài khoản */}
                  <TableCell className="px-3 py-2.5 ">
                    {String(account.status || "").toUpperCase() === "LIVE" ? (
                      <span className="font-semibold text-emerald-600">
                        Đang hoạt động
                      </span>
                    ) : String(account.status || "").toUpperCase() === "DIE" ? (
                      <span className="font-semibold text-red-500">
                        Không hoạt động
                      </span>
                    ) : (
                      <span className="font-semibold text-slate-400">
                        {account.status || "Chưa kiểm tra"}
                      </span>
                    )}
                  </TableCell>

                  {/* Trạng thái đăng nhập */}
                  <TableCell className="px-3 py-2.5">
                    {loggedIn && (
                      <span className="font-semibold text-emerald-600">
                        Đã đăng nhập
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
            {!accountsLoading && !displayedAccounts.length && (
              <TableRow className="text-xs hover:bg-white">
                <TableCell colSpan={5} className="px-4 py-10 text-center">
                  <div className="flex flex-col items-center justify-center space-y-2">
                    <Users className="size-8 text-slate-300" />
                    <p className="text-xs font-semibold text-slate-600">
                      {effectiveAccounts.length === 0
                        ? "Chưa có tài khoản Facebook"
                        : "Không tìm thấy tài khoản Facebook phù hợp"}
                    </p>
                    <p className="max-w-md text-[11px] text-slate-400">
                      {effectiveAccounts.length === 0
                        ? "Thêm tài khoản trong Quản lý tài khoản Facebook, sau đó quay lại để chọn."
                        : "Chỉ tài khoản đã đăng nhập được hiển thị. Thử từ khóa khác hoặc làm mới danh sách."}
                    </p>
                    {effectiveAccounts.length === 0 ? (
                      <div className="pt-2">
                        <Link
                          href="/accounts"
                          className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-xs font-semibold text-white shadow-xs hover:bg-primary/90"
                        >
                          <Plus className="size-3.5" /> Quản lý tài khoản
                          Facebook
                        </Link>
                      </div>
                    ) : null}
                  </div>
                </TableCell>
              </TableRow>
            )}
            {accountsLoading &&
              Array.from({ length: 5 }, (_, idx) => (
                <TableRow
                  key={`acc-skeleton-${idx}`}
                  className="text-xs hover:bg-white"
                >
                  <TableCell className="px-3 py-2.5">
                    <Skeleton className="size-4 rounded" />
                  </TableCell>
                  <TableCell className="px-2 py-2.5">
                    <div className="flex items-center gap-2.5">
                      <Skeleton className="size-8 rounded-full" />
                      <div className="space-y-1.5">
                        <Skeleton className="h-3.5 w-32" />
                        <Skeleton className="h-3 w-24" />
                      </div>
                    </div>
                  </TableCell>
                  <TableCell className="px-3 py-2.5">
                    <Skeleton className="h-5 w-16 rounded-full" />
                  </TableCell>
                  <TableCell className="px-3 py-2.5">
                    <Skeleton className="h-3.5 w-20" />
                  </TableCell>
                  <TableCell className="px-3 py-2.5">
                    <Skeleton className="h-3.5 w-16" />
                  </TableCell>
                </TableRow>
              ))}
          </TableBody>
        </Table>
      </div>

      {/* Thông tin tài khoản */}
      <div className="mt-2.5 flex flex-wrap items-center justify-end gap-2 text-xs text-slate-500">
        <span className="flex items-center gap-1.5 text-slate-700 text-right">
          <MousePointerClick className=" text-primary" size={20} />
          <span>Giữ và kéo chuột để chọn nhiều tài khoản cùng lúc</span>
        </span>
      </div>
      <div className="mt-4 border-t border-slate-100 pt-4 text-xs text-slate-500">
        {selectedAccountKeys.length > 0 ? (
          <>
            <strong>Đã chọn</strong>:{" "}
            <strong>
              {selectedAccountKeys.length}/{effectiveAccounts.length}
            </strong>{" "}
            Tài khoản
          </>
        ) : (
          "Chưa chọn tài khoản nào"
        )}
      </div>
    </SectionCard>
  );
}
