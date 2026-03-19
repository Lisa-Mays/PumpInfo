use tauri::Manager;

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

      // Spawn the Python backend sidecar
      let handle = app.handle().clone();
      tauri::async_runtime::spawn(async move {
        match handle.shell().sidecar("pumpdash-backend") {
          Ok(cmd) => {
            let cmd = cmd.args(["--host", "127.0.0.1", "--port", "8765"]);
            match cmd.spawn() {
              Ok((mut _rx, child)) => {
                // Store the child so it gets killed when the app exits
                log::info!("Backend sidecar started (pid: {:?})", child.pid());
              }
              Err(e) => {
                log::warn!("Failed to spawn backend sidecar: {}. Running without it — start backend manually.", e);
              }
            }
          }
          Err(e) => {
            log::warn!("Backend sidecar not found: {}. Running without it — start backend manually.", e);
          }
        }
      });

      Ok(())
    })
    .run(tauri::generate_context!())
    .expect("error while running tauri application");
}