fn main() {
    if std::env::var("PROFILE").as_deref() == Ok("release") {
        assert!(std::path::Path::new("runtime/python.exe").is_file()
            && std::env::var("TAURI_CONFIG").unwrap_or_default().contains("runtime/"),
            "Stage Python with scripts/prepare-runtime.ps1 and use npm run package:windows");
    }
    tauri_build::build();
}
