import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const rawService = await readFile(new URL("./service.js", import.meta.url), "utf8");
const patchedService = rawService
  .replace('import api from "@/services/api";', "const api = globalThis.__m11TestApi;")
  .replace('import { API_BASE } from "@/config/constants";', 'const API_BASE = "http://localhost:8000";')
  .replace(
    'import { pickSaveTarget, writeSaveTarget } from "./shared/saveFile.mjs";',
    "const pickSaveTarget = async () => ({ cancelled: true }); const writeSaveTarget = async () => ({});",
  );

let seq = 0;
async function loadService(apiMock) {
  globalThis.__m11TestApi = apiMock;
  const events = [];
  globalThis.window = {
    dispatchEvent: (ev) => {
      events.push(ev.type);
      return true;
    },
  };
  const mod = await import(
    `data:text/javascript;base64,${Buffer.from(patchedService).toString("base64")}#${seq++}`
  );
  return { mod, events };
}

test("deleteScannedPages fires PAGE_LISTS_EVENT so saved category counts refresh immediately", async () => {
  const calls = [];
  const { mod, events } = await loadService({
    delete: async (url, cfg) => {
      calls.push({ url, cfg });
      return { deleted: 2, requested: 2 };
    },
  });

  const res = await mod.deleteScannedPages({ page_keys: ["p1", "p2"] });
  assert.deepEqual(res, { deleted: 2, requested: 2 });
  assert.equal(calls[0].url, "/api/page-scanner/pages");
  assert.deepEqual(events, [mod.PAGE_LISTS_EVENT]);
});

test("deleteSearchKeyword fires PAGE_LISTS_EVENT so categories containing tag pages update their count", async () => {
  const { mod, events } = await loadService({
    delete: async () => ({ keyword: "#test", deleted_pages: 2, deleted_sessions: 1 }),
  });

  const res = await mod.deleteSearchKeyword("#test");
  assert.equal(res.deleted_pages, 2);
  assert.deepEqual(events, [mod.PAGE_LISTS_EVENT]);
});

test("deletePageFollowers fires FOLLOWER_LISTS_EVENT so follower category counts refresh", async () => {
  const { mod, events } = await loadService({
    delete: async () => ({ deleted: 3, requested: 3 }),
  });

  await mod.deletePageFollowers({ follower_ids: [1, 2, 3] });
  assert.deepEqual(events, [mod.FOLLOWER_LISTS_EVENT]);
});

test("countAllPages reads total from /api/page-scanner/pages without filters", async () => {
  const calls = [];
  const { mod } = await loadService({
    get: async (url, cfg) => {
      calls.push({ url, cfg });
      return { items: [], total: 84 };
    },
  });

  const n = await mod.countAllPages();
  assert.equal(n, 84);
  assert.equal(calls[0].url, "/api/page-scanner/pages");
  assert.deepEqual(calls[0].cfg.params, { page: 1, page_size: 1 });
});
