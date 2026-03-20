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
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }

      // Spawn the Python backend sidecar
      match app.shell().sidecar("pumpdash-backend") {
        Ok(cmd) => {
          match cmd.spawn() {
            Ok((_rx, child)) => {
              log::info!("Backend sidecar spawned");
              let state = app.state::<BackendProcess>();
              *state.0.lock().unwrap() = Some(child);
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
        let state = window.state::<BackendProcess>();
        let mut guard = state.0.lock().unwrap();
        if let Some(child) = guard.take() {
          let _ = child.kill();
          log::info!("Backend sidecar killed");
        }
      }
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}