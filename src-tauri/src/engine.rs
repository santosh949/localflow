//! Local Python process lifecycle and authenticated stream transport.
use serde::Deserialize;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::atomic::Ordering;
use std::time::{SystemTime, UNIX_EPOCH};

static SESSION: std::sync::OnceLock<(u16, String)> = std::sync::OnceLock::new();

pub(crate) fn session() -> &'static (u16, String) {
    SESSION.get_or_init(|| {
        let socket = std::net::TcpListener::bind(("127.0.0.1", 0)).expect("loopback unavailable");
        (socket.local_addr().unwrap().port(), uuid::Uuid::new_v4().to_string())
    })
}

pub(crate) fn api(path: &str) -> String {
    format!("http://127.0.0.1:{}{}", session().0, path)
}

pub(crate) fn local_client() -> reqwest::Client {
    reqwest::Client::builder().no_proxy().redirect(reqwest::redirect::Policy::none())
        .timeout(std::time::Duration::from_secs(90)).build().expect("local client")
}

fn find_sidecar_paths() -> Option<(PathBuf, PathBuf, PathBuf)> {
    let install = std::env::current_exe().ok()?.parent()?.to_owned();
    let bundled = install.join("runtime").join("python.exe");
    let scripts = install.join("_up_").join("sidecar");
    if bundled.is_file() && scripts.join("server.py").is_file() {
        return Some((scripts.clone(), bundled, scripts.join("server.py")));
    }
    if !cfg!(debug_assertions) {
        return None;
    }
    let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent()?.join("sidecar");
    let py = dir.join(".venv/Scripts/python.exe");
    let srv = dir.join("server.py");
    (py.is_file() && srv.is_file()).then_some((dir, py, srv))
}

static LAST_SPAWN_MS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub(crate) fn spawn_sidecar_if_needed() -> Option<Child> {
    let now_ms = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0);
    let prev = LAST_SPAWN_MS.load(Ordering::Relaxed);
    if prev > 0 && now_ms.saturating_sub(prev) < 8000 {
        return None;
    }
    LAST_SPAWN_MS.store(now_ms, Ordering::Relaxed);

    let (sidecar_dir, py, srv) = find_sidecar_paths()?;
    let mut cmd = Command::new(py);
    cmd.env_remove("PYTHONHOME").env_remove("PYTHONPATH").env("PYTHONNOUSERSITE", "1").env("LOCALFLOW_PORT", session().0.to_string()).env("LOCALFLOW_TOKEN", &session().1).arg(srv).current_dir(sidecar_dir);
    if let Ok(appdata) = std::env::var("APPDATA") {
        let log_dir = PathBuf::from(appdata).join("LocalFlow");
        let _ = std::fs::create_dir_all(&log_dir);
        if let Ok(log_file) = std::fs::File::create(log_dir.join("sidecar.log")) {
            if let Ok(err_file) = log_file.try_clone() {
                cmd.stdout(log_file).stderr(err_file);
            }
        }
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    cmd.spawn().ok()
}

#[derive(Deserialize)]
pub(crate) struct SidecarTranscribeResp {
    pub formatted_text: String,
    pub latency_ms: u64,
}

pub(crate) async fn send_stream_chunk(
    client: &reqwest::Client,
    session_id: &str,
    chunk_index: u32,
    profile: &str,
    wav_bytes: Vec<u8>,
) -> Result<(), String> {
    let part = reqwest::multipart::Part::bytes(wav_bytes)
        .file_name("chunk.wav")
        .mime_str("audio/wav")
        .map_err(|e| e.to_string())?;
    let form = reqwest::multipart::Form::new()
        .text("session_id", session_id.to_string())
        .text("app_profile", profile.to_owned())
        .text("chunk_index", chunk_index.to_string())
        .part("audio", part);
    client
        .post(api("/stream/chunk")).bearer_auth(&session().1)
        .multipart(form)
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(|e| format!("Chunk unavailable: {e}"))?;
    Ok(())
}

pub(crate) async fn finish_stream_to_sidecar(
    expected: u32,
    client: &reqwest::Client,
    session_id: &str,
    wav_bytes: Vec<u8>,
    total_audio_ms: u64,
    app_name: String,
    app_profile: String,
    raw_mode: bool,
    prefer_local: bool,
    private_mode: bool,
) -> Result<SidecarTranscribeResp, String> {
    let part = reqwest::multipart::Part::bytes(wav_bytes)
        .file_name("tail.wav")
        .mime_str("audio/wav")
        .map_err(|e| e.to_string())?;

    let form = reqwest::multipart::Form::new()
        .text("session_id", session_id.to_string())
        .text("app_name", app_name)
        .text("app_profile", app_profile)
        .text("expected_chunks", expected.to_string())
        .text("raw_mode", raw_mode.to_string())
        .text("prefer_local", prefer_local.to_string())
        .text("private_mode", private_mode.to_string())
        .text("total_audio_ms", total_audio_ms.to_string())
        .part("audio", part);

    let resp = client
        .post(api("/stream/finish")).bearer_auth(&session().1)
        .multipart(form)
        .send()
        .await
        .map_err(|e| format!("Sidecar unreachable: {e}"))?;

    if !resp.status().is_success() {
        let txt = resp.text().await.unwrap_or_default();
        return Err(format!("Sidecar error: {txt}"));
    }

    resp.json::<SidecarTranscribeResp>()
        .await
        .map_err(|e| format!("Invalid sidecar JSON: {e}"))
}


/// Keep an unacknowledged chunk until the final retry at key release.
#[derive(Default)]
pub(crate) struct UploadState {
    pub count: u32,
    pub pending: Option<(u32, &'static str, Vec<u8>)>,
}
