function isAbortError(err) {
  return err?.name === "AbortError";
}
export function triggerBrowserDownload(
  blob,
  fileName,
  {
    doc = typeof document !== "undefined" ? document : null,
    urlApi = typeof URL !== "undefined" ? URL : null,
  } = {},
) {
  if (!doc || !urlApi) throw new Error("Môi trường hiện tại không hỗ trợ tải tệp.");
  const url = urlApi.createObjectURL(blob);
  const link = doc.createElement("a");
  link.href = url;
  link.download = fileName;
  doc.body?.appendChild?.(link);
  link.click();
  doc.body?.removeChild?.(link);
  urlApi.revokeObjectURL(url);
}
export async function saveBlobFile(
  blob,
  {
    suggestedName = "export.csv",
    types = [],
    win = typeof window !== "undefined" ? window : null,
    doc = typeof document !== "undefined" ? document : null,
    urlApi = typeof URL !== "undefined" ? URL : null,
  } = {},
) {
  if (win && typeof win.showSaveFilePicker === "function") {
    try {
      const pickerOpts = types?.length ? { suggestedName, types } : { suggestedName };
      const handle = await win.showSaveFilePicker(pickerOpts);
      const writable = await handle.createWritable();
      try {
        await writable.write(blob);
        await writable.close();
      } catch (writeErr) {
        await writable.abort?.().catch(() => {});
        throw writeErr;
      }
      return { status: "saved", fileName: handle.name || suggestedName };
    } catch (err) {
      if (isAbortError(err)) return { status: "cancelled", fileName: suggestedName };
    }
  }
  triggerBrowserDownload(blob, suggestedName, { doc, urlApi });
  return { status: "downloaded", fileName: suggestedName };
}
export async function pickSaveTarget({ suggestedName = "export", types = [], win = typeof window !== "undefined" ? window : null } = {}) {
  if (win && typeof win.showSaveFilePicker === "function") {
    try {
      const handle = await win.showSaveFilePicker(types?.length ? { suggestedName, types } : { suggestedName });
      return { handle, fileName: handle.name || suggestedName };
    } catch (err) {
      if (isAbortError(err)) return { cancelled: true, fileName: suggestedName };
    }
  }
  return { handle: null, fileName: suggestedName };
}
export async function writeSaveTarget(
  target,
  blob,
  { doc = typeof document !== "undefined" ? document : null, urlApi = typeof URL !== "undefined" ? URL : null } = {},
) {
  if (target?.handle) {
    const writable = await target.handle.createWritable();
    try {
      await writable.write(blob);
      await writable.close();
    } catch (writeErr) {
      await writable.abort?.().catch(() => {});
      throw writeErr;
    }
    return { status: "saved", fileName: target.fileName };
  }
  triggerBrowserDownload(blob, target?.fileName || "export", { doc, urlApi });
  return { status: "downloaded", fileName: target?.fileName || "export" };
}
export async function saveCsvContent(csvText, fileName, envOpts = {}) {
  const text = String(csvText ?? "");
  const withBom = text.startsWith("\uFEFF") ? text : `\uFEFF${text}`;
  const blob = new Blob([withBom], { type: "text/csv;charset=utf-8;" });
  return saveBlobFile(blob, {
    suggestedName: fileName,
    types: [{ description: "Tệp Excel / CSV", accept: { "text/csv": [".csv"] } }],
    ...envOpts,
  });
}
export function pickSelectedPagesForSave(allPages = [], selectedKeys = []) {
  if (!Array.isArray(selectedKeys) || selectedKeys.length === 0) {
    return { ok: false, keys: [], reason: "empty_selection" };
  }
  const pickedSet = new Set(selectedKeys.filter(Boolean));
  if (pickedSet.size === 0) {
    return { ok: false, keys: [], reason: "empty_selection" };
  }
  const keys = [];
  const seen = new Set();
  for (const page of allPages || []) {
    const key = page?.page_key;
    if (key && pickedSet.has(key) && !seen.has(key)) {
      seen.add(key);
      keys.push(key);
    }
  }
  if (!keys.length) {
    return { ok: false, keys: [], reason: "no_matching_pages" };
  }
  return { ok: true, keys, reason: null };
}