use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::{AppHandle, Manager, RunEvent};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const SHUTDOWN_URL: &str = "http://127.0.0.1:8765/shutdown";
// uvicorn usually exits well inside a second after /shutdown
const SHUTDOWN_WAIT: Duration = Duration::from_secs(3);

struct Backend {
  // per-launch secret the sidecar requires on every request, so other users
  // of the pc, and programs that can only send it requests, can't use its api
  token: String,
  child: Mutex<Option<CommandChild>>,
  // set by the event drain when the sidecar process ends
  exited: Arc<AtomicBool>,
  // set once the app starts stopping it, so an expected exit isn't logged as a crash
  stopping: Arc<AtomicBool>,
}

fn new_token() -> String {
  let mut bytes = [0u8; 32];
  getrandom::fill(&mut bytes).expect("no os random source");
  bytes.iter().map(|b| format!("{b:02x}")).collect()
}

#[tauri::command]
fn api_token(backend: tauri::State<'_, Backend>) -> String {
  backend.token.clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  let app = tauri::Builder::default()
    // first, so a second launch exits before it spawns a backend of its own;
    // it brings the running window forward instead
    .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
      if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
      }
    }))
    .plugin(tauri_plugin_shell::init())
    .invoke_handler(tauri::generate_handler![api_token])
    .manage(Backend {
      token: new_token(),
      child: Mutex::new(None),
      exited: Arc::new(AtomicBool::new(false)),
      stopping: Arc::new(AtomicBool::new(false)),
    })
    .setup(|app| {
      let log_level = if cfg!(debug_assertions) {
        log::LevelFilter::Debug
      } else {
        log::LevelFilter::Warn
      };
      app.handle().plugin(
        tauri_plugin_log::Builder::default()
          .level(log_level)
          .build(),
      )?;
      spawn_backend(app.handle());
      Ok(())
    })
    .on_window_event(|window, event| {
      if let tauri::WindowEvent::Destroyed = event {
        stop_backend(window.app_handle());
      }
    })
    .build(tauri::generate_context!())
    .expect("error while building tauri application");

  app.run(|app_handle, event| {
    // also covers an exit that doesn't go through the window closing
    if let RunEvent::Exit = event {
      stop_backend(app_handle);
    }
  });
}

fn spawn_backend(app: &AppHandle) {
  let cmd = match app.shell().sidecar("pumpdash-backend") {
    Ok(cmd) => cmd,
    Err(e) => {
      log::warn!("Backend sidecar not found: {e}. Run the backend manually.");
      return;
    }
  };
  let state = app.state::<Backend>();
  let (mut rx, child) = match cmd.env("PUMPDASH_TOKEN", &state.token).spawn() {
    Ok(spawned) => spawned,
    Err(e) => {
      log::warn!("Backend sidecar failed to start: {e}. Run the backend manually.");
      return;
    }
  };
  log::info!("Backend sidecar started, pid {}", child.pid());

  *state.child.lock().unwrap_or_else(|e| e.into_inner()) = Some(child);
  let exited = state.exited.clone();
  let stopping = state.stopping.clone();

  // drain the pipes so a full buffer never blocks the sidecar. the backend
  // logs to %APPDATA%/PumpDash/pumpdash.log; stderr only carries a crash from
  // before its logging starts, so that goes to this app's log
  tauri::async_runtime::spawn(async move {
    while let Some(event) = rx.recv().await {
      match event {
        CommandEvent::Stderr(line) => {
          log::warn!("[backend] {}", String::from_utf8_lossy(&line).trim_end());
        }
        CommandEvent::Error(e) => log::warn!("[backend] {e}"),
        CommandEvent::Terminated(status) => {
          exited.store(true, Ordering::SeqCst);
          if stopping.load(Ordering::SeqCst) {
            log::info!("Backend exited, code {:?}", status.code);
          } else {
            // e.g. port 8765 still held by an earlier copy that never exited
            log::warn!(
              "Backend exited unexpectedly, code {:?}, signal {:?}",
              status.code,
              status.signal
            );
          }
        }
        _ => {}
      }
    }
  });
}

fn stop_backend(app: &AppHandle) {
  let state = app.state::<Backend>();
  let Some(child) = state.child.lock().unwrap_or_else(|e| e.into_inner()).take() else {
    return;
  };
  state.stopping.store(true, Ordering::SeqCst);
  // already gone, e.g. it never got port 8765: whatever answers there belongs
  // to another copy of the app, so don't ask it to shut down
  if state.exited.load(Ordering::SeqCst) {
    return;
  }

  // ask first so the backend closes its sessions cleanly. straight to
  // localhost: a system HTTP proxy must never see the token
  let asked = reqwest::blocking::Client::builder()
    .no_proxy()
    .timeout(Duration::from_millis(800))
    .build()
    .and_then(|client| client.post(SHUTDOWN_URL).bearer_auth(&state.token).send())
    .is_ok_and(|resp| resp.status().is_success());
  if asked {
    let deadline = Instant::now() + SHUTDOWN_WAIT;
    while !state.exited.load(Ordering::SeqCst) && Instant::now() < deadline {
      std::thread::sleep(Duration::from_millis(50));
    }
  }
  if state.exited.load(Ordering::SeqCst) {
    return;
  }

  log::warn!("Backend did not stop when asked; killing it");
  // the pyinstaller onefile bootloader runs python as a child process. kill
  // python while the bootloader's pid still exists: killing the bootloader
  // first leaves python orphaned and holding port 8765
  #[cfg(windows)]
  {
    if kill_tree(child.pid()) {
      return;
    }
  }
  #[cfg(unix)]
  {
    kill_children(child.pid());
  }
  if let Err(e) = child.kill() {
    log::warn!("Backend kill failed: {e}");
  }
}

#[cfg(windows)]
fn kill_tree(pid: u32) -> bool {
  use std::os::windows::process::CommandExt;
  // keep taskkill from flashing a console window
  const CREATE_NO_WINDOW: u32 = 0x0800_0000;
  match std::process::Command::new("taskkill")
    .args(["/T", "/F", "/PID", &pid.to_string()])
    .creation_flags(CREATE_NO_WINDOW)
    .status()
  {
    Ok(status) if status.success() => true,
    Ok(status) => {
      log::warn!("taskkill failed: {status}");
      false
    }
    Err(e) => {
      log::warn!("taskkill could not run: {e}");
      false
    }
  }
}

#[cfg(unix)]
fn kill_children(pid: u32) {
  match std::process::Command::new("pkill")
    .args(["-KILL", "-P", &pid.to_string()])
    .status()
  {
    // pkill exits 1 when nothing matched, e.g. python already exited
    Ok(status) if matches!(status.code(), Some(0) | Some(1)) => {}
    Ok(status) => log::warn!("pkill failed: {status}"),
    Err(e) => log::warn!("pkill could not run: {e}"),
  }
}
