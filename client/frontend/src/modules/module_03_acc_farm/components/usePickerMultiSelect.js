"use client";
import { useMemo } from "react";
import useRowMultiSelect from "@/modules/module_10_group_scan/components/useRowMultiSelect";
export default function usePickerMultiSelect({ rows, getKey, getUrl, selected, setSelected }) {
  const selectedInView = useMemo(() => new Set(rows.map(getKey).filter((key) => selected.has(key))), [rows, getKey, selected]);
  return useRowMultiSelect({
    rows,
    allRows: rows,
    selected: selectedInView,
    getId: getKey,
    onChange: (nextInView) =>
      setSelected((prev) => {
        const next = new Map(prev);
        rows.forEach((row) => {
          const key = getKey(row);
          if (nextInView.has(key)) next.set(key, getUrl(row));
          else next.delete(key);
        });
        return next;
      }),
  });
}