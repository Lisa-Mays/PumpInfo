use tauri_plugin_shell::ShellExt;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    .plugin(tauri_plugin_shell::init())
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }

      // Spawn the Python backend sidecar.
      // In dev mode the binary may not exist — that's fine,
      // the backend is run manually during development.
      match app.shell().sidecar("pumpdash-backend") {
        Ok(cmd) => {
          match cmd.spawn() {
            Ok((_rx, _child)) => {
              log::info!("Backend sidecar spawned");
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
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}