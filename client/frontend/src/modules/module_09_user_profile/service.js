import api from "@/services/api";
export async function getSettings() {
  return api.get("/api/settings");
}
export async function getProxies() {
  return api.get("/api/proxies");
}
export async function getKeys() {
  return api.get("/api/keys");
}
export async function getUserBackupStatus() {
  return api.get("/api/v1/backup/status");
}
export async function createUserBackup() {
  return api.post("/api/v1/backup/create", {});
}
export async function restoreUserBackup() {
  return api.post("/api/v1/backup/restore", {});
}
export async function deleteUserBackup() {
  return api.delete("/api/v1/backup");
}