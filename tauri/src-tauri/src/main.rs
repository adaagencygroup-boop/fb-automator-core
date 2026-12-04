#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use std::fs::OpenOptions;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, Url, WindowEvent};
use tauri_plugin_deep_link::DeepLinkExt;
use tauri_plugin_notification::NotificationExt;
#[cfg(windows)]
use std::os::windows::process::CommandExt;
struct SidecarState {
  child: Arc<Mutex<Option<Child>>>,
  shutting_down: Arc<AtomicBool>,
  allow_exit: Arc<AtomicBool>,
  notified_tray: Arc<AtomicBool>,
}
fn request_engine_shutdown_http() {
  let _ = Command::new("curl")
    .args(["-X", "POST", "http://127.0.0.1:28129/api/shutdown"])
    .stdout(Stdio::null())
    .stderr(Stdio::null())
    .status();
}
fn force_kill_engine_processes() {
  #[cfg(windows)]
  {
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    for image in ["local_engine.exe", "chromedriver.exe"] {
      let _ = Command::new("taskkill")
        .args(["/F", "/IM", image, "/T"])
        .creation_flags(CREATE_NO_WINDOW)
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status();
    }
  }
  #[cfg(not(windows))]
  {
    let _ = Command::new("pkill")
      .args(["-f", "local_engine"])
      .stdout(Stdio::null())
      .stderr(Stdio::null())
      .status();
  }
}
fn stop_local_engine(state: &SidecarState) {
  state.shutting_down.store(true, Ordering::SeqCst);
  log_line("Stopping local_engine before update/exit");
  request_engine_shutdown_http();
  if let Ok(mut lock) = state.child.lock() {
    if let Some(mut child) = lock.take() {
      let _ = child.kill();
      let _ = child.wait();
    }
  }
  force_kill_engine_processes();
  thread::sleep(Duration::from_millis(1500));
}
#[tauri::command]
fn prepare_for_update(state: tauri::State<'_, SidecarState>) -> Result<(), String> {
  state.allow_exit.store(true, Ordering::SeqCst);
  stop_local_engine(&state);
  Ok(())
}
#[tauri::command]
fn get_machine_hwid() -> Result<String, String> {
  #[cfg(windows)]
  {
    let script = concat!(
      "$u=(Get-CimInstance Win32_ComputerSystemProduct).UUID; ",
      "$c=(Get-CimInstance Win32_Processor | Select-Object -First 1).ProcessorId; ",
      "$raw=\"$u::$c\"; ",
      "$sha=[System.Security.Cryptography.SHA256]::Create(); ",
      "$hash=$sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($raw)); ",
      "(-join ($hash | ForEach-Object { $_.ToString('x2') }))"
    );
    let output = Command::new("powershell")
      .args(["-NoProfile", "-Command", script])
      .stdout(Stdio::piped())
      .stderr(Stdio::piped())
      .creation_flags(0x0800_0000)
      .output()
      .map_err(|e| format!("Không chạy được PowerShell HWID: {e}"))?;
    if !output.status.success() {
      let err = String::from_utf8_lossy(&output.stderr);
      return Err(format!("Lỗi thu thập HWID: {err}"));
    }
    let hwid = String::from_utf8_lossy(&output.stdout)
      .trim()
      .to_ascii_lowercase();
    if hwid.len() == 64 && hwid.chars().all(|c| c.is_ascii_hexdigit()) {
      return Ok(hwid);
    }
    return Err(format!("HWID không hợp lệ: {hwid}"));
  }
  #[cfg(not(windows))]
  {
    Err("get_machine_hwid chỉ hỗ trợ Windows".into())
  }
}
fn is_module5_deep_link(url: &Url) -> bool {
  url.scheme() == "fbautomator"
    && url.host_str() == Some("open")
    && url.path() == "/module-5"
    && url.username().is_empty()
    && url.password().is_none()
    && url.query().is_none()
    && url.fragment().is_none()
}
fn focus_main_window(app: &AppHandle) {
  if let Some(window) = app.get_webview_window("main") {
    let _ = window.show();
    let _ = window.unminimize();
    let _ = window.set_focus();
  }
}
fn open_chat_window(app: &AppHandle) {
  focus_main_window(app);
  if let Some(window) = app.get_webview_window("main") {
    if let Ok(mut destination) = window.url() {
      let current_path = destination.path();
      if current_path != "/chat" && current_path != "/chat/" {
        destination.set_path("/chat");
        destination.set_query(None);
        destination.set_fragment(None);
        let _ = window.navigate(destination);
      }
    }
  }
}
fn handle_module5_deep_link(app: &AppHandle, urls: Vec<Url>) {
  if !urls.iter().any(is_module5_deep_link) {
    return;
  }
  focus_main_window(app);
  if let Some(window) = app.get_webview_window("main") {
    if let Ok(mut destination) = window.url() {
      destination.set_path("/pages/list");
      destination.set_query(None);
      destination.set_fragment(None);
      if let Err(error) = window.navigate(destination) {
        log_line(&format!("Could not navigate to Module 5 from deep link: {error}"));
      }
    }
  }
}
fn chrono_like_now() -> String {
  use std::time::{SystemTime, UNIX_EPOCH};
  let secs = SystemTime::now()
    .duration_since(UNIX_EPOCH)
    .map(|d| d.as_secs())
    .unwrap_or(0);
  format!("{secs}")
}
fn log_line(msg: &str) {
  let path = log_path();
  if let Some(parent) = path.parent() {
    let _ = std::fs::create_dir_all(parent);
  }
  if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(&path) {
    let _ = writeln!(f, "[{}] {}", chrono_like_now(), msg);
  }
  eprintln!("{}", msg);
}
#[cfg(target_os = "linux")]
fn linux_data_dir() -> PathBuf {
  std::env::var_os("XDG_DATA_HOME")
    .filter(|value| !value.is_empty())
    .map(PathBuf::from)
    .unwrap_or_else(|| {
      std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir)
        .join(".local/share")
    })
    .join("FBAutomator")
}
fn log_directory() -> PathBuf {
  #[cfg(target_os = "linux")]
  {
    linux_data_dir().join("logs")
  }
  #[cfg(not(target_os = "linux"))]
  {
    std::env::var_os("LOCALAPPDATA")
      .map(|p| PathBuf::from(p).join("FB_Page_Automator"))
      .unwrap_or_else(|| PathBuf::from("."))
  }
}
fn log_path() -> PathBuf {
  log_directory().join("tauri_sidecar.log")
}
#[cfg(all(not(debug_assertions), target_os = "linux"))]
fn sidecar_temp_dir() -> PathBuf {
  linux_data_dir().join("engine-temp")
}
#[cfg(all(not(debug_assertions), not(target_os = "linux")))]
fn sidecar_temp_dir() -> PathBuf {
  let candidates = [
    PathBuf::from(r"F:\FB_Page_Automator\engine-temp"),
    std::env::current_exe()
      .ok()
      .and_then(|p| p.parent().map(|d| d.join("engine-temp")))
      .unwrap_or_else(|| PathBuf::from("engine-temp")),
    std::env::var_os("LOCALAPPDATA")
      .map(|p| {
        PathBuf::from(p)
          .join("FB_Page_Automator")
          .join("engine-temp")
      })
      .unwrap_or_else(|| PathBuf::from("engine-temp")),
  ];
  for dir in candidates {
    let drive_ok = dir
      .components()
      .next()
      .map(|c| {
        let s = c.as_os_str().to_string_lossy();
        if s.len() >= 2 && s.as_bytes().get(1) == Some(&b':') {
          PathBuf::from(format!("{}\\", &s[..2])).exists()
        } else {
          true
        }
      })
      .unwrap_or(true);
    if !drive_ok {
      continue;
    }
    if std::fs::create_dir_all(&dir).is_ok() {
      return dir;
    }
  }
  PathBuf::from(r"F:\FB_Page_Automator\engine-temp")
}
#[cfg(not(debug_assertions))]
fn resolve_sidecar_exe() -> Option<PathBuf> {
  let dir = std::env::current_exe().ok()?.parent()?.to_path_buf();
  let engine_name = if cfg!(windows) { "local_engine.exe" } else { "local_engine" };
  let onedir = dir.join("local_engine").join(engine_name);
  if onedir.is_file() {
    return Some(onedir);
  }
  for name in [
    "local_engine.exe",
    "local_engine-x86_64-pc-windows-msvc.exe",
    "local_engine",
  ] {
    let p = dir.join(name);
    if p.is_file() {
      return Some(p);
    }
  }
  None
}
fn spawn_local_engine() -> Option<Child> {
  #[cfg(debug_assertions)]
  let (exe, work_dir, engine_args) = {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
      .parent()?
      .to_path_buf();
    let venv = if cfg!(target_os = "windows") {
      root.join(".venv/Scripts/python.exe")
    } else {
      root.join(".venv/bin/python")
    };
    let python = std::env::var_os("FB_ENGINE_PYTHON")
      .map(PathBuf::from)
      .unwrap_or_else(|| {
        if venv.is_file() {
          venv
        } else {
          PathBuf::from(if cfg!(target_os = "windows") {
            "python"
          } else {
            "python3"
          })
        }
      });
    let args = vec![
      "-u".to_owned(),
      root.join("engine.py").to_string_lossy().into_owned(),
    ];
    (python, root, args)
  };
  #[cfg(not(debug_assertions))]
  let exe = match resolve_sidecar_exe() {
    Some(p) => p,
    None => {
      log_line("local_engine.exe not found next to app");
      return None;
    }
  };
  let log_dir = log_directory();
  let _ = std::fs::create_dir_all(&log_dir);
  let stdout_path = log_dir.join("local_engine.out.log");
  let stderr_path = log_dir.join("local_engine.err.log");
  let stdout_file = OpenOptions::new()
    .create(true)
    .append(true)
    .open(&stdout_path)
    .ok()
    .map(Stdio::from)
    .unwrap_or(Stdio::null());
  let stderr_file = OpenOptions::new()
    .create(true)
    .append(true)
    .open(&stderr_path)
    .ok()
    .map(Stdio::from)
    .unwrap_or(Stdio::null());
  log_line(&format!("Spawning engine: {:?}", exe));
  #[cfg(all(not(debug_assertions), target_os = "linux"))]
  let work_dir = linux_data_dir();
  #[cfg(all(not(debug_assertions), not(target_os = "linux")))]
  let work_dir = exe
    .parent()
    .unwrap_or(std::path::Path::new("."))
    .to_path_buf();
  #[cfg(not(debug_assertions))]
  let engine_args: Vec<String> = Vec::new();
  let mut cmd = Command::new(&exe);
  #[cfg(not(debug_assertions))]
  {
    let temp_dir = sidecar_temp_dir();
    let _ = std::fs::create_dir_all(&temp_dir);
    cmd.env("TEMP", &temp_dir)
      .env("TMP", &temp_dir)
      .env("TMPDIR", &temp_dir);
  }
  cmd.args(&engine_args)
    .args(["--port", "28129"])
    .current_dir(&work_dir)
    .stdin(Stdio::null())
    .stdout(stdout_file)
    .stderr(stderr_file);
  #[cfg(windows)]
  {
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
    cmd.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);
  }
  match cmd.spawn() {
    Ok(child) => {
      log_line(&format!("Spawned local_engine pid={}", child.id()));
      Some(child)
    }
    Err(err) => {
      log_line(&format!("Spawn failed: {}", err));
      None
    }
  }
}
fn wait_for_engine_ready(timeout_secs: u64) -> bool {
  let deadline = std::time::Instant::now() + Duration::from_secs(timeout_secs);
  while std::time::Instant::now() < deadline {
    if let Ok(resp) = ureq_health() {
      if resp {
        log_line("Engine health OK");
        return true;
      }
    }
    thread::sleep(Duration::from_millis(1500));
  }
  log_line("Engine health timeout — UI sẽ tự retry");
  false
}
fn ureq_health() -> Result<bool, ()> {
  use std::io::{Read, Write as IoWrite};
  use std::net::TcpStream;
  let mut stream =
    TcpStream::connect_timeout(&"127.0.0.1:28129".parse().unwrap(), Duration::from_secs(8))
      .map_err(|_| ())?;
  stream.set_read_timeout(Some(Duration::from_secs(8))).ok();
  stream.set_write_timeout(Some(Duration::from_secs(8))).ok();
  let req = "GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
  stream.write_all(req.as_bytes()).map_err(|_| ())?;
  let mut buf = String::new();
  let _ = stream.read_to_string(&mut buf);
  Ok(buf.contains("200") || buf.contains("online"))
}
fn start_engine_watchdog(child_arc: Arc<Mutex<Option<Child>>>, shutting_down: Arc<AtomicBool>) {
  thread::spawn(move || {
    let mut backoff_secs: u64 = 2;
    loop {
      if shutting_down.load(Ordering::SeqCst) {
        break;
      }
      thread::sleep(Duration::from_secs(3));
      if shutting_down.load(Ordering::SeqCst) {
        break;
      }
      let mut need_respawn = false;
      if let Ok(mut lock) = child_arc.lock() {
        match lock.as_mut() {
          Some(child) => match child.try_wait() {
            Ok(Some(status)) => {
              log_line(&format!(
                "local_engine đã thoát (status={status}) — sẽ khởi động lại"
              ));
              *lock = None;
              need_respawn = true;
            }
            Ok(None) => {}
            Err(err) => {
              log_line(&format!("try_wait lỗi: {err} — spawn lại"));
              *lock = None;
              need_respawn = true;
            }
          },
          None => {
            need_respawn = true;
          }
        }
      }
      if !need_respawn {
        backoff_secs = 2;
        continue;
      }
      if ureq_health().unwrap_or(false) {
        log_line("Port 28129 vẫn OK — không spawn trùng");
        backoff_secs = 2;
        continue;
      }
      if shutting_down.load(Ordering::SeqCst) {
        break;
      }
      log_line(&format!(
        "Respawn local_engine (backoff {backoff_secs}s)…"
      ));
      if let Some(child) = spawn_local_engine() {
        if let Ok(mut lock) = child_arc.lock() {
          *lock = Some(child);
        }
        let _ = wait_for_engine_ready(90);
        backoff_secs = 2;
      } else {
        thread::sleep(Duration::from_secs(backoff_secs));
        backoff_secs = (backoff_secs * 2).min(30);
      }
    }
  });
}
fn main() {
  let sidecar_child: Arc<Mutex<Option<Child>>> = Arc::new(Mutex::new(None));
  let shutting_down = Arc::new(AtomicBool::new(false));
  let allow_exit = Arc::new(AtomicBool::new(false));
  let notified_tray = Arc::new(AtomicBool::new(false));
  let child_for_setup = Arc::clone(&sidecar_child);
  let child_for_watch = Arc::clone(&sidecar_child);
  let shutting_for_watch = Arc::clone(&shutting_down);
  let app = tauri::Builder::default()
    .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
      focus_main_window(app);
    }))
    .plugin(tauri_plugin_deep_link::init())
    .plugin(tauri_plugin_shell::init())
    .plugin(tauri_plugin_notification::init())
    .plugin(tauri_plugin_process::init())
    .plugin(tauri_plugin_updater::Builder::new().build())
    .manage(SidecarState {
      child: Arc::clone(&sidecar_child),
      shutting_down: Arc::clone(&shutting_down),
      allow_exit: Arc::clone(&allow_exit),
      notified_tray: Arc::clone(&notified_tray),
    })
    .invoke_handler(tauri::generate_handler![prepare_for_update, get_machine_hwid])
    .setup(move |_app| {
      #[cfg(all(debug_assertions, windows))]
      if let Err(error) = _app.deep_link().register_all() {
        log_line(&format!("Could not register the development deep link: {error}"));
      }
      let app_handle = _app.handle().clone();
      _app.deep_link().on_open_url(move |event| {
        if event.urls().iter().any(is_module5_deep_link) {
          focus_main_window(&app_handle);
        }
      });
      if let Ok(Some(urls)) = _app.deep_link().get_current() {
        handle_module5_deep_link(_app.handle(), urls);
      }

      // Khay hệ thống (System Tray) kiểu Zalo PC: đóng cửa sổ sẽ chạy ngầm để nhận thông báo đẩy
      let show_item = MenuItem::with_id(_app, "tray_show", "Mở ứng dụng", true, None::<&str>)?;
      let chat_item = MenuItem::with_id(_app, "tray_chat", "Mở Quản lý Chat Page", true, None::<&str>)?;
      let sep_item = PredefinedMenuItem::separator(_app)?;
      let quit_item = MenuItem::with_id(_app, "tray_quit", "Thoát hoàn toàn", true, None::<&str>)?;
      let tray_menu = Menu::with_items(_app, &[&show_item, &chat_item, &sep_item, &quit_item])?;

      let mut tray_builder = TrayIconBuilder::with_id("main-tray")
        .menu(&tray_menu)
        .tooltip("Facebook Automator Pro — Đang chạy ngầm nhận thông báo")
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
          "tray_show" => {
            focus_main_window(app);
          }
          "tray_chat" => {
            open_chat_window(app);
          }
          "tray_quit" => {
            if let Some(state) = app.try_state::<SidecarState>() {
              state.allow_exit.store(true, Ordering::SeqCst);
              if !state.shutting_down.swap(true, Ordering::SeqCst) {
                stop_local_engine(state.inner());
              }
            }
            app.exit(0);
          }
          _ => {}
        })
        .on_tray_icon_event(|tray, event| {
          if let TrayIconEvent::Click {
            button: MouseButton::Left,
            button_state: MouseButtonState::Up,
            ..
          } = event
          {
            focus_main_window(tray.app_handle());
          }
        });

      if let Some(icon) = _app.default_window_icon() {
        tray_builder = tray_builder.icon(icon.clone());
      }
      if let Err(err) = tray_builder.build(_app) {
        log_line(&format!("Could not create system tray icon: {err}"));
      }

      log_line("==== App setup: start local_engine ====");
      if let Some(child) = spawn_local_engine() {
        let mut state_lock = child_for_setup.lock().unwrap();
        *state_lock = Some(child);
      }
      start_engine_watchdog(child_for_watch, shutting_for_watch);
      thread::spawn(|| {
        wait_for_engine_ready(180);
      });
      Ok(())
    })
    .build(tauri::generate_context!())
    .expect("Error while building Tauri application");
  app.run(move |app_handle, event| match event {
    RunEvent::WindowEvent {
      label,
      event: WindowEvent::CloseRequested { api, .. },
      ..
    } => {
      let should_exit = app_handle
        .try_state::<SidecarState>()
        .map(|s| s.allow_exit.load(Ordering::SeqCst))
        .unwrap_or(false);
      if !should_exit && label == "main" {
        api.prevent_close();
        if let Some(window) = app_handle.get_webview_window("main") {
          let _ = window.hide();
        }
        if let Some(state) = app_handle.try_state::<SidecarState>() {
          if !state.notified_tray.swap(true, Ordering::SeqCst) {
            let _ = app_handle
              .notification()
              .builder()
              .title("Facebook Automator Pro đang chạy ngầm")
              .body("Ứng dụng đã thu gọn xuống khay hệ thống để tiếp tục nhận thông báo tin nhắn mới. Nhấp chuột phải vào biểu tượng khay để thoát hoàn toàn.")
              .show();
          }
        }
      } else if let Some(state) = app_handle.try_state::<SidecarState>() {
        if !state.shutting_down.swap(true, Ordering::SeqCst) {
          stop_local_engine(state.inner());
        }
      }
    }
    RunEvent::ExitRequested { api, .. } => {
      let should_exit = app_handle
        .try_state::<SidecarState>()
        .map(|s| s.allow_exit.load(Ordering::SeqCst))
        .unwrap_or(false);
      if !should_exit {
        api.prevent_exit();
      } else if let Some(state) = app_handle.try_state::<SidecarState>() {
        if !state.shutting_down.swap(true, Ordering::SeqCst) {
          stop_local_engine(state.inner());
        }
      }
    }
    RunEvent::Exit => {
      if let Some(state) = app_handle.try_state::<SidecarState>() {
        if !state.shutting_down.swap(true, Ordering::SeqCst) {
          stop_local_engine(state.inner());
        }
      }
    }
    _ => {}
  });
}
#[cfg(test)]
mod deep_link_tests {
  use super::is_module5_deep_link;
  use tauri::Url;
  #[test]
  fn accepts_only_the_fixed_module5_link_without_oauth_data() {
    let valid = Url::parse("fbautomator://open/module-5").unwrap();
    assert!(is_module5_deep_link(&valid));
    for invalid in [
      "fbautomator://open/other",
      "https://open/module-5",
      "fbautomator://open/module-5?access_token=secret",
      "fbautomator://open/module-5#state=secret",
      "fbautomator://other/module-5",
    ] {
      assert!(!is_module5_deep_link(&Url::parse(invalid).unwrap()), "{invalid}");
    }
  }
}