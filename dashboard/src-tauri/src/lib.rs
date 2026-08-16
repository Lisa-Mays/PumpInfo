use tauri_plugin_shell::ShellExt;
use tauri_plugin_shell::process::CommandChild;
use std::sync::Mutex;
use tauri::Manager;

struct BackendProcess(Mutex<Option<CommandChild>>);

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    .plugin(tauri_plugin_shell::init())
    .manage(BackendProcess(Mutex::new(None)))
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

      // Spawn the Python backend sidecar
      match app.shell().sidecar("pumpdash-backend") {
        Ok(cmd) => {
          match cmd.spawn() {
            Ok((mut rx, child)) => {
              log::info!("Backend sidecar spawned");
              let state = app.state::<BackendProcess>();
              *state.0.lock().unwrap_or_else(|e| e.into_inner()) = Some(child);
              // drain stdout so windows pipe buffer doesn't fill and block the sidecar
              tauri::async_runtime::spawn(async move {
                while let Some(_event) = rx.recv().await {
                  // discard, sidecar logs to %APPDATA%/PumpDash/pumpdash.log
                }
              });
            }
            Err(e) => {
              log::warn!("Backend sidecar failed to spawn: {e}. Run the backend manually.");
            }
          }
        }
        Err(e) => {
          log::warn!("Backend sidecar not found: {e}. Run the backend manually.");
        }
      }

      Ok(())
    })
    .on_window_event(|window, event| {
      if let tauri::WindowEvent::Destroyed = event {
        // graceful shutdown first, pyinstaller child process survives kill()
        let _ = reqwest::blocking::Client::new()
          .post("http://127.0.0.1:8765/shutdown")
          .timeout(std::time::Duration::from_millis(800))
          .send();

        let state = window.state::<BackendProcess>();
        let mut guard = state.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(child) = guard.take() {
          #[cfg(target_os = "windows")]
          let pid = child.pid();
          let _ = child.kill();
          #[cfg(target_os = "windows")]
          {
            // pyinstaller onefile spawns a child of its own, kill the whole tree
            let _ = std::process::Command::new("taskkill")
              .args(["/T", "/F", "/PID", &pid.to_string()])
              .status();
          }
          log::info!("Backend sidecar killed");
        }
      }
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}
