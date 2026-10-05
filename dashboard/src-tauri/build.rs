fn main() {
  // tauri.conf.json takes the app version from package.json; rebuild when it changes
  println!("cargo:rerun-if-changed=../package.json");
  tauri_build::build()
}
