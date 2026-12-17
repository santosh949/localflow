#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod audio;
mod focus;
mod hotkey;
mod os_features;
mod paste;
mod window_ctx;

use audio::AudioRecorder;
use hotkey::{set_active_hotkey_vk, spawn_hotkey_listener, HotkeyEvent};
use paste::paste_text_at_cursor;
use std::process::Child;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    mpsc, Arc, Mutex,
};
use std::time::{SystemTime, UNIX_EPOCH};
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    AppHandle, Emitter, Manager, RunEvent, State, WindowEvent,
};
use window_ctx::detect_foreground_context;

mod engine;
use engine::*;

#[tauri::command]
fn sidecar_session() -> (u16, String) {
    session().clone()
}

struct AppSettings {
    raw_mode: bool,
    prefer_local: bool,
    private_mode: bool,
    mute_while_recording: bool,
    audio_chime: bool,
}

struct SharedState {
    settings: Mutex<AppSettings>,
    sidecar: Mutex<Option<Child>>,
}

#[tauri::command]
fn update_settings(
    state: State<'_, SharedState>,
    raw_mode: bool,
    prefer_local: bool,
    private_mode: bool,
    mute_while_recording: Option<bool>,
    audio_chime: Option<bool>,
) -> Result<(), String> {
    let mut guard = state.settings.lock().map_err(|e| e.to_string())?;
    guard.raw_mode = raw_mode;
    guard.prefer_local = prefer_local;
    guard.private_mode = private_mode;
    if let Some(m) = mute_while_recording {
        guard.mute_while_recording = m;
    }
    if let Some(c) = audio_chime {
        guard.audio_chime = c;
    }
    Ok(())
}

#[tauri::command]
fn get_autostart() -> bool {
    os_features::get_autostart_enabled()
}

#[tauri::command]
fn set_autostart(enabled: bool) -> Result<(), String> {
    os_features::set_autostart_enabled(enabled)
}

#[tauri::command]
fn hide_pill(app: AppHandle) {
    emit_pill(&app, "idle", "Ready");
}

#[tauri::command]
fn set_hotkey(vk: u32) {
    set_active_hotkey_vk(vk);
}

fn position_pill(pill: &tauri::WebviewWindow, w: u32, h: u32) {
    let _ = pill.set_size(tauri::LogicalSize::new(w as f64, h as f64));
    if let Ok(Some(monitor)) = pill.primary_monitor() {
        let size = monitor.size();
        let scale = monitor.scale_factor();
        let pw = (w as f64 * scale) as i32;
        let ph = (h as f64 * scale) as i32;
        let x = (size.width as i32 - pw) / 2;
        let y = size.height as i32 - ph - (48.0 * scale) as i32;
        let _ = pill.set_position(tauri::PhysicalPosition::new(x, y));
    }
}

fn emit_pill(app: &AppHandle, state: &str, label: &str) {
    emit_pill_with_text(app, state, label, None, false);
}

fn emit_pill_with_text(
    app: &AppHandle,
    state: &str,
    label: &str,
    text: Option<&str>,
    copy_only: bool,
) {
    let _ = app.emit(
        "pill-state",
        serde_json::json!({ "state": state, "label": label, "text": text, "copy_only": copy_only }),
    );
    if let Some(pill) = app.get_webview_window("pill") {
        if state == "idle" {
            let _ = pill.hide();
        } else {
            if copy_only {
                position_pill(&pill, 380, 138);
            } else {
                position_pill(&pill, 260, 46);
            }
            let _ = pill.show();
        }
    }
}

#[cfg(windows)]
fn configure_pill_noactivate(app: &AppHandle) {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::WindowsAndMessaging::{
        GetWindowLongW, SetWindowLongW, GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW,
    };

    if let Some(pill) = app.get_webview_window("pill") {
        if let Ok(hwnd) = pill.hwnd() {
            unsafe {
                let raw = HWND(hwnd.0);
                let ex = GetWindowLongW(raw, GWL_EXSTYLE);
                SetWindowLongW(
                    raw,
                    GWL_EXSTYLE,
                    ex | (WS_EX_NOACTIVATE.0 as i32) | (WS_EX_TOOLWINDOW.0 as i32),
                );
            }
        }
        if let Ok(Some(monitor)) = pill.primary_monitor() {
            let size = monitor.size();
            let x = (size.width as i32 - 284) / 2;
            let y = size.height as i32 - 96;
            let _ = pill.set_position(tauri::PhysicalPosition::new(x, y));
        }
    }
}

#[cfg(not(windows))]
fn configure_pill_noactivate(_app: &AppHandle) {}

fn main() {
    let (tx, rx) = mpsc::channel::<HotkeyEvent>();
    spawn_hotkey_listener(tx);
    let sidecar_child = spawn_sidecar_if_needed();

    let app = tauri::Builder::default()
        .manage(SharedState {
            settings: Mutex::new(AppSettings {
                raw_mode: false,
                prefer_local: true,
                private_mode: true,
                mute_while_recording: false,
                audio_chime: true,
            }),
            sidecar: Mutex::new(sidecar_child),
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    let _ = window.hide();
                    api.prevent_close();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            sidecar_session,
            update_settings,
            hide_pill,
            set_hotkey,
            get_autostart,
            set_autostart
        ])
        .setup(move |app| {
            configure_pill_noactivate(app.handle());

            let open_item = MenuItem::with_id(app, "open", "Open Dashboard", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Quit LocalFlow", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open_item, &quit_item])?;

            TrayIconBuilder::new()
                .menu(&menu)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;

            let app_handle = app.handle().clone();
            std::thread::spawn(move || {
                let rt = tokio::runtime::Runtime::new().expect("tokio runtime");
                let http_client = local_client();
                struct ActiveSession {
                    rec: AudioRecorder,
                    session_id: String,
                    stop_flag: Arc<AtomicBool>,
                    upload_lock: Arc<tokio::sync::Mutex<UploadState>>,
                    was_muted: Option<bool>,
                    target: Option<focus::Target>,
                    generation: u64,
                }
                let mut active: Option<ActiveSession> = None;

                while let Ok(ev) = rx.recv() {
                    match ev {
                        HotkeyEvent::StartListening => {
                            if active.is_none() {
                                let generation = hotkey::generation();
                                let target = focus::Target::capture();
                                let (mute_rec, chime) = app_handle
                                    .state::<SharedState>()
                                    .settings
                                    .lock()
                                    .map(|s| (s.mute_while_recording, s.audio_chime))
                                    .unwrap_or((false, true));
                                if chime {
                                    os_features::play_chime(true);
                                }
                                let was_muted = if mute_rec {
                                    os_features::set_system_mute(true)
                                } else {
                                    None
                                };
                                match AudioRecorder::start(app_handle.clone()) {
                                    Ok(rec) => {
                                        let sid = format!(
                                            "s-{}",
                                            SystemTime::now()
                                                .duration_since(UNIX_EPOCH)
                                                .map(|d| d.as_millis())
                                                .unwrap_or(0)
                                        );
                                        let stop_flag = Arc::new(AtomicBool::new(false));
                                        let upload_lock = Arc::new(tokio::sync::Mutex::new(UploadState::default()));
                                        let (buf, rate) = rec.clone_chunk_handle();

                                        let profile = detect_foreground_context().profile.as_str();
                                        let sf_bg = Arc::clone(&stop_flag);
                                        let ul_bg = Arc::clone(&upload_lock);
                                        let sid_bg = sid.clone();
                                        let cl_bg = http_client.clone();
                                        rt.spawn(async move {
                                            let mut idx = 0u32;
                                            loop {
                                                tokio::time::sleep(
                                                    std::time::Duration::from_millis(250),
                                                )
                                                .await;
                                                if sf_bg.load(Ordering::Relaxed) {
                                                    break;
                                                }
                                                let mut expected = ul_bg.lock().await;
                                                if sf_bg.load(Ordering::Relaxed) {
                                                    break;
                                                }
                                                // Wait for a pause after ten seconds. Cap continuous speech at twenty.
                                                if let Some(wav) =
                                                    AudioRecorder::drain_wav16k_on_silence(
                                                        &buf, rate, 10000, 20000,
                                                    )
                                                {
                                                    expected.count += 1;
                                                    if send_stream_chunk(&cl_bg, &sid_bg, idx, profile, wav.clone()).await.is_err() {
                                                        tokio::time::sleep(std::time::Duration::from_millis(250)).await;
                                                        if send_stream_chunk(&cl_bg, &sid_bg, idx, profile, wav.clone()).await.is_err() {
                                                            expected.pending = Some((idx, profile, wav));
                                                            break;
                                                        }
                                                    }
                                                    idx += 1;
                                                }
                                            }
                                        });

                                        active = Some(ActiveSession {
                                            target,
                                            generation,
                                            rec,
                                            session_id: sid,
                                            stop_flag,
                                            upload_lock,
                                            was_muted,
                                        });
                                        emit_pill(&app_handle, "listening", "Listening...");
                                    }
                                    Err(e) => {
                                        if matches!(was_muted, Some(false)) {
                                            let _ = os_features::set_system_mute(false);
                                        }
                                        eprintln!("Mic error: {e}");
                                        emit_pill(&app_handle, "error", "Mic Error");
                                    }
                                }
                            }
                        }
                        HotkeyEvent::CancelListening => {
                            if let Some(sess) = active.take() {
                                sess.stop_flag.store(true, Ordering::Relaxed);
                                if matches!(sess.was_muted, Some(false)) {
                                    let _ = os_features::set_system_mute(false);
                                }
                                drop(sess.rec);
                                let client = http_client.clone();
                                rt.spawn(async move {
                                    let _lock = sess.upload_lock.lock().await;
                                    let _ = client.post(api("/stream/cancel")).bearer_auth(&session().1)
                                        .form(&[("session_id", sess.session_id)]).send().await;
                                });
                                emit_pill(&app_handle, "idle", "Ready");
                            }
                        }
                        HotkeyEvent::StopListening => {
                            if let Some(sess) = active.take() {
                                sess.stop_flag.store(true, Ordering::Relaxed);
                                if matches!(sess.was_muted, Some(false)) {
                                    let _ = os_features::set_system_mute(false);
                                }
                                let (raw_mode, prefer_local, private_mode, chime) = app_handle
                                    .state::<SharedState>()
                                    .settings
                                    .lock()
                                    .map(|s| (s.raw_mode, s.prefer_local, s.private_mode, s.audio_chime))
                                    .unwrap_or((false, true, true, true));
                                if chime {
                                    os_features::play_chime(false);
                                }
                                emit_pill(&app_handle, "processing", "Formatting...");
                                std::thread::sleep(std::time::Duration::from_millis(20));
                                let (tail_wav, total_audio_ms) = sess.rec.stop_to_wav16k();
                                let ctx = detect_foreground_context();

                                let finish = async {
                                    let mut uploads = sess.upload_lock.lock().await;
                                    if let Some((idx, profile, wav)) = uploads.pending.take() {
                                        send_stream_chunk(&http_client, &sess.session_id, idx, profile, wav)
                                            .await.map_err(|_| "Missing audio chunk".to_string())?;
                                    }
                                    finish_stream_to_sidecar(
                                        uploads.count,
                                        &http_client,
                                        &sess.session_id,
                                        tail_wav,
                                        total_audio_ms,
                                        ctx.app_name,
                                        ctx.profile.as_str().to_string(),
                                        raw_mode,
                                        prefer_local,
                                        private_mode,
                                    )
                                    .await
                                };
                                let res = rt.block_on(async {
                                    tokio::select! {
                                        biased;
                                        _ = hotkey::wait_for_escape(sess.generation) => None,
                                        result = finish => Some(result),
                                    }
                                });
                                if res.is_none() || hotkey::generation() != sess.generation {
                                    let client = http_client.clone();
                                    rt.spawn(async move {
                                        let _guard = sess.upload_lock.lock().await;
                                        let _ = client.post(api("/stream/cancel")).bearer_auth(&session().1)
                                            .form(&[("session_id", sess.session_id)]).send().await;
                                    });
                                    emit_pill(&app_handle, "idle", "Cancelled");
                                    continue;
                                }

                                match res.unwrap() {
                                    Ok(out) => {
                                        if !out.formatted_text.is_empty() {
                                            if let Some(target) = sess.target.filter(|t| ctx.has_text_caret && t.current()) {
                                                let pre_paste_text = if private_mode { None } else { window_ctx::read_focused_text() };
                                                if let Err(e) =
                                                    paste_text_at_cursor(&out.formatted_text, &target, private_mode)
                                                {
                                                    eprintln!("Paste error: {e}");
                                                    emit_pill(&app_handle, "error", "Paste Blocked");
                                                    continue;
                                                }
                                                if !private_mode { paste::spawn_post_paste_learn(
                                                    target,
                                                    out.formatted_text.clone(),
                                                    pre_paste_text,
                                                    ctx.profile.as_str().to_string(),
                                                ); }
                                                let msg = format!("Done ({}ms)", out.latency_ms);
                                                emit_pill_with_text(
                                                    &app_handle,
                                                    "done",
                                                    &msg,
                                                    Some(&out.formatted_text),
                                                    false,
                                                );
                                                let ah_hide = app_handle.clone();
                                                rt.spawn(async move {
                                                    tokio::time::sleep(
                                                        std::time::Duration::from_millis(650),
                                                    )
                                                    .await;
                                                    emit_pill(&ah_hide, "idle", "Ready");
                                                });
                                            } else {
                                                emit_pill_with_text(
                                                    &app_handle,
                                                    "done",
                                                    "Focus changed or unavailable. Copy text manually.",
                                                    Some(&out.formatted_text),
                                                    true,
                                                );
                                                let ah_hide = app_handle.clone();
                                                rt.spawn(async move {
                                                    tokio::time::sleep(
                                                        std::time::Duration::from_millis(5500),
                                                    )
                                                    .await;
                                                    emit_pill(&ah_hide, "idle", "Ready");
                                                });
                                            }
                                        } else {
                                            emit_pill(&app_handle, "idle", "Ready");
                                        }
                                    }
                                    Err(e) => {
                                        eprintln!("Sidecar error: {e}");
                                        if e.contains("Sidecar unreachable") {
                                            if let Ok(mut guard) = app_handle.state::<SharedState>().sidecar.lock() {
                                                if guard.as_mut().and_then(|child| child.try_wait().ok()).flatten().is_some() || guard.is_none() {
                                                    *guard = spawn_sidecar_if_needed();
                                                }
                                            }
                                            emit_pill(&app_handle, "error", "Starting AI Engine...");
                                        } else {
                                            emit_pill(&app_handle, "error", if e.contains("Missing audio") { "Incomplete audio - please repeat" } else { "Sidecar Error" });
                                        }
                                        std::thread::sleep(std::time::Duration::from_millis(1200));
                                        emit_pill(&app_handle, "idle", "Ready");
                                    }
                                }
                            }
                        }
                    }
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building LocalFlow");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Ok(mut guard) = app_handle.state::<SharedState>().sidecar.lock() {
                if let Some(mut child) = guard.take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
