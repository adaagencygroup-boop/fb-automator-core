import urllib.request
import subprocess
import webbrowser
import argparse
import signal
import time
import sys
import os
from pathlib import Path
if hasattr(sys.stdout, "reconfigure"):
  try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
  except Exception:
    pass
baseDir = Path(__file__).resolve().parent
clientBackendDir = baseDir / "client" / "backend"
clientFrontendDir = baseDir / "client" / "frontend"
serverBackendDir = baseDir / "server" / "backend"
serverAdminDir = baseDir / "server" / "admin"
clientLogsDir = baseDir / "client" / "logs"
serverLogsDir = baseDir / "server" / "logs"
clientBackendURL = "http://127.0.0.1:28129/api/health"
clientFrontendURL = "http://127.0.0.1:3000"
serverBackendURL = "http://127.0.0.1:28130/api/health"
serverAdminURL = "http://127.0.0.1:3010/login"
def hasServerEnv() -> bool:
  if (os.environ.get("DATABASE_URL") or "").strip().startswith(("postgres://", "postgresql://")):
    return True
  for candidate in (serverBackendDir / ".env", baseDir / "server" / ".env"):
    if candidate.is_file():
      return True
  return False
def freePort(port: int):
  if sys.platform == "win32":
    try:
      cmd = f'powershell -Command "Get-NetTCPConnection -LocalPort {port} -ErrorAction SilentlyContinue | ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }}"'
      subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
      pass
def printLogTail(logFile: Path, maxLines: int = 20):
  if not logFile.exists():
    return
  try:
    lines = logFile.read_text(encoding="utf-8", errors="replace").splitlines()
    print("\n----------")
    for line in lines[-maxLines:]:
      print(f"  {line}")
  except Exception:
    pass
def waitForURL(URL: str, timeout: int = 40, proc: subprocess.Popen = None, serviceName: str = "Service", logFile: Path = None) -> bool:
  startTime = time.time()
  URLsToCheck = [URL]
  if "localhost" in URL:
    URLsToCheck.append(URL.replace("localhost", "127.0.0.1"))
  elif "127.0.0.1" in URL:
    URLsToCheck.append(URL.replace("127.0.0.1", "localhost"))
  while time.time() - startTime < timeout:
    if proc and proc.poll() is not None:
      print(f"  (Error) {serviceName} Da Dung Voi Exit Code {proc.poll()}!")
      if logFile:
        printLogTail(logFile)
      return False
    for targetURL in URLsToCheck:
      try:
        req = urllib.request.Request(targetURL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as response:
          if response.status in (200, 304):
            return True
      except Exception:
        pass
    time.sleep(1)
  if logFile:
    printLogTail(logFile)
  return False
def killProcessTree(PID: int):
  try:
    if sys.platform == "win32":
      subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(PID)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
      )
    else:
      os.kill(PID, signal.SIGTERM)
  except Exception:
    pass
def npmCmd():
  return "npm.cmd" if os.name == "nt" else "npm"
def spawn(cmd, cwd, logPath: Path, envExtra=None):
  logPath.parent.mkdir(parents=True, exist_ok=True)
  logFile = open(logPath, "w", encoding="utf-8", errors="replace")
  env = os.environ.copy()
  if envExtra:
    env.update(envExtra)
  proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=logFile, stderr=subprocess.STDOUT, env=env)
  proc.fbLog = logFile
  return proc
def closeProc(proc):
  if not proc:
    return
  logFile = getattr(proc, "fbLog", None)
  killProcessTree(proc.pid)
  if logFile:
    logFile.close()
def tailLog(logPath: Path):
  if not logPath.exists():
    return
  text = logPath.read_text(encoding="utf-8", errors="replace").strip()
  if not text:
    return
  print(f"  (Log) {logPath.name}:")
  for line in text.splitlines()[-8:]:
    print(f"    {line}")
def runProject(openBrowser: bool = True, clientOnly: bool = False, serverOnly: bool = False, localAuth: bool = False):
  print("=" * 70)
  print("(OK) Khoi Dong Facebook Automator Pro (Client / Server)")
  print("=" * 70)
  startClient = not serverOnly
  startServer = (not clientOnly) and (serverOnly or hasServerEnv())
  if startClient:
    freePort(28129)
    freePort(3000)
  if startServer:
    freePort(28130)
    freePort(3010)
  clientBackendProc = None
  clientFrontendProc = None
  serverBackendProc = None
  serverAdminProc = None
  try:
    if startServer:
      print("\n(Server 1/2) Server Backend (28130)")
      serverLogPath = serverLogsDir / "server.log"
      serverBackendProc = spawn(
        [sys.executable, "-u", "server.py", "--host", "127.0.0.1", "--port", "28130"],
        serverBackendDir,
        serverLogPath,
        envExtra={"FB_RUNTIME_MODE": "server", "ENGINE_HOST": "127.0.0.1", "ENGINE_PORT": "28130"},
      )
      if waitForURL(serverBackendURL, timeout=180, proc=serverBackendProc, serviceName="Server Backend", logFile=serverLogPath):
        print("  (OK) Server Backend: http://127.0.0.1:28130")
      else:
        print("  (Error) Server Backend Ko Phan Hoi")
        return False
      print("\n(Server 2/2) Admin Frontend (3010)")
      adminLogPath = serverLogsDir / "admin.log"
      serverAdminProc = spawn(
        [npmCmd(), "run", "dev", "--", "--webpack"],
        serverAdminDir,
        adminLogPath,
        envExtra={"NEXT_PUBLIC_URL": "http://127.0.0.1:28130"},
      )
      if waitForURL(serverAdminURL, timeout=60, proc=serverAdminProc, serviceName="Admin UI", logFile=adminLogPath):
        print("  (OK) Admin Frontend: http://127.0.0.1:3010")
      else:
        print("  (Error) Admin Frontend Ko Phan Hoi Sau 60s")
        return False
    elif not clientOnly:
      print("\n(Info) Bo Qua Server (28130 / 3010) Vi Chua Co server/.env Hoac DATABASE_URL")
    if startClient:
      clientEnv = {"FB_RUNTIME_MODE": "local"}
      if localAuth and startServer:
        clientEnv["AUTH_SERVER_URL"] = "http://127.0.0.1:28130"
      print("\n(Client 1/2) Client Backend (28129)")
      engineLogPath = clientLogsDir / "engine.log"
      clientBackendProc = spawn(
        [sys.executable, "-u", "engine.py", "--port", "28129"],
        clientBackendDir,
        engineLogPath,
        envExtra=clientEnv,
      )
      if waitForURL(clientBackendURL, timeout=1200, proc=clientBackendProc, serviceName="Client Backend", logFile=engineLogPath):
        print("  (OK) Client Backend: http://127.0.0.1:28129")
        print("  (OK) Swagger:        http://127.0.0.1:28129/docs")
      else:
        print("  (Error) Client Backend Ko Phan Hoi Sau 1200s")
        if engineLogPath.exists():
          steps = [line for line in engineLogPath.read_text(encoding="utf-8", errors="replace").splitlines() if "[Startup]" in line]
          if steps:
            print(f"  (Startup) {steps[-1]}")
        return False
      print("\n(Client 2/2) Client Frontend (3000)")
      frontendLogPath = clientLogsDir / "frontend.log"
      clientFrontendProc = spawn(
        [npmCmd(), "run", "dev", "--", "-H", "127.0.0.1", "-p", "3000", "--webpack"],
        clientFrontendDir,
        frontendLogPath,
      )
      if waitForURL(clientFrontendURL, timeout=180, proc=clientFrontendProc, serviceName="Client Frontend", logFile=frontendLogPath):
        print("  (OK) Client Frontend: http://127.0.0.1:3000")
      else:
        print("  (Error) Client Frontend Ko Phan Hoi Sau 180s")
        return False
    print("\n" + "=" * 70)
    print("(OK) Tat Ca Da Len")
    if startClient:
      print("  >> Client Frontend: http://127.0.0.1:3000")
      print("  >> Client Backend:  http://127.0.0.1:28129")
    if startServer:
      print("  >> Admin Frontend:  http://127.0.0.1:3010")
      print("  >> Server Backend:  http://127.0.0.1:28130")
    print("=" * 70)
    if openBrowser:
      if startClient:
        webbrowser.open("http://127.0.0.1:3000")
      if startServer:
        webbrowser.open("http://127.0.0.1:3010/login")
    print("\n(Info) Nhan (Ctrl + C) De Dung Tat Ca")
    while True:
      time.sleep(1)
  except KeyboardInterrupt:
    print("\n(Info) Nhan Tin Hieu Dung Tu Nguoi Dung")
  except Exception as exc:
    print(f"\n(Error) Loi Ngoai Y Muon: {exc}")
    return False
  finally:
    print("\n(Cleanup) Dang Dong Tien Trinh Con")
    closeProc(clientBackendProc)
    closeProc(clientFrontendProc)
    closeProc(serverBackendProc)
    closeProc(serverAdminProc)
    if startClient:
      freePort(28129)
      freePort(3000)
    if startServer:
      freePort(28130)
      freePort(3010)
    print("(Cleanup Done) Hoan Tat Don Dep, Tat Ca Cac Cong Da Duoc Giai Phong!")
  return True
if __name__ == "__main__":
  parser = argparse.ArgumentParser(description="Facebook Automator Pro Dev Runner")
  parser.add_argument("--no-browser", action="store_true", help="Ko Tu Dong Mo Trinh Duyet")
  parser.add_argument("--client-only", action="store_true", help="Chi Chay Client (28129 + 3000)")
  parser.add_argument("--server-only", action="store_true", help="Chi Chay Server (28130 + 3010)")
  parser.add_argument("--local-auth", action="store_true", help="Tro Client Auth/Backup Ve Server Local (28130)")
  args = parser.parse_args()
  success = runProject(
    openBrowser=not args.no_browser,
    clientOnly=args.client_only,
    serverOnly=args.server_only,
    localAuth=args.local_auth,
  )
  sys.exit(0 if success else 1)