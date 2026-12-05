import argparse
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
sys.modules["simplejson"] = json
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
  sys.path.insert(0, str(_BACKEND_DIR))
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from config.constants import RUN_SCHEMA_MIGRATIONS
from core.database.models import init_core_tables
from core.startup import startup_step
from modules.module_auth.router import admin_router, auth_router
from modules.module_webhook.router import webhook_router
from modules.module_auth.schema import init_auth_tables
from modules.module_auth.service import ensure_admin
if hasattr(sys.stdout, "reconfigure"):
  try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
  except Exception:
    pass
async def _init_server_schemas():
  if RUN_SCHEMA_MIGRATIONS:
    with startup_step("Core Tables"):
      await asyncio.to_thread(init_core_tables)
    with startup_step("Authentication Schema"):
      await asyncio.to_thread(init_auth_tables)
  with startup_step("Admin Account"):
    await asyncio.to_thread(ensure_admin)
@asynccontextmanager
async def lifespan(_app: FastAPI):
  await _init_server_schemas()
  print("[Server Engine] Auth, Subscriptions & Backup Ready", flush=True)
  try:
    yield
  finally:
    print("[Server Engine] Shutting Down Cleanly!", flush=True)
app = FastAPI(title="Facebook Automator Server API", version="2.0.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(webhook_router)
def _cors_extra_origins() -> list[str]:
  raw = os.environ.get("CORS_ORIGINS", "").strip()
  if not raw:
    return []
  return [part.strip().rstrip("/") for part in raw.split(",") if part.strip()]
app.add_middleware(
  CORSMiddleware,
  allow_origins=_cors_extra_origins(),
  allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1|tauri\.localhost)(:\d+)?|tauri://localhost|asset://localhost)$",
  allow_credentials=True,
  allow_methods=["*"],
  allow_headers=["*"],
)
@app.get("/api/health")
async def health_check():
  return {
    "status": "online",
    "mode": "server",
    "app": "Facebook Automator Server API",
    "version": "2.0.0",
    "port": int(os.environ.get("ENGINE_PORT", "28129")),
  }
def main():
  parser = argparse.ArgumentParser(description="Facebook Automator Server API")
  parser.add_argument("--port", type=int, default=int(os.environ.get("ENGINE_PORT", "28129")))
  parser.add_argument("--host", type=str, default=os.environ.get("ENGINE_HOST", "0.0.0.0"))
  parser.add_argument("--reload", action="store_true")
  args = parser.parse_args()
  print(f"[Server Engine] Listening on http://{args.host}:{args.port}")
  if args.reload:
    uvicorn.run("server:app", host=args.host, port=args.port, reload=True, log_level="info")
  else:
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
if __name__ == "__main__":
  main()