#[cfg(windows)]
pub fn paste_text_at_cursor(text: &str, target: &crate::focus::Target, private_mode: bool) -> Result<(), String> {
    use std::ffi::c_void;
    use std::ptr::copy_nonoverlapping;
    use std::thread;
    use std::time::Duration;
    use windows::Win32::Foundation::{HANDLE, HGLOBAL};
    use windows::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, GetClipboardData,
        IsClipboardFormatAvailable, OpenClipboard, SetClipboardData,
    };
    use windows::Win32::System::Memory::{GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE};
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP, VIRTUAL_KEY,
        VK_CONTROL, VK_V,
    };

    const CF_UNICODETEXT_U32: u32 = 13;

    unsafe fn read_clipboard_text() -> Option<String> {
        if IsClipboardFormatAvailable(CF_UNICODETEXT_U32).is_err() {
            return None;
        }
        if OpenClipboard(None).is_err() {
            return None;
        }
        let result = (|| {
            let handle = GetClipboardData(CF_UNICODETEXT_U32).ok()?;
            let ptr = GlobalLock(HGLOBAL(handle.0)) as *const u16;
            if ptr.is_null() {
                return None;
            }
            let mut len = 0usize;
            while *ptr.add(len) != 0 {
                len += 1;
            }
            let slice = std::slice::from_raw_parts(ptr, len);
            let s = String::from_utf16_lossy(slice);
            let _ = GlobalUnlock(HGLOBAL(handle.0));
            Some(s)
        })();
        let _ = CloseClipboard();
        result
    }

    unsafe fn write_clipboard_text(s: &str) -> Result<(), String> {
        let wide: Vec<u16> = s.encode_utf16().chain(std::iter::once(0)).collect();
        let bytes = wide.len() * std::mem::size_of::<u16>();

        OpenClipboard(None).map_err(|e| format!("OpenClipboard failed: {e}"))?;
        let res = (|| {
            EmptyClipboard().map_err(|e| format!("EmptyClipboard failed: {e}"))?;
            let hmem = GlobalAlloc(GMEM_MOVEABLE, bytes)
                .map_err(|e| format!("GlobalAlloc failed: {e}"))?;
            let ptr = GlobalLock(hmem) as *mut u16;
            if ptr.is_null() {
                return Err("GlobalLock failed".to_string());
            }
            copy_nonoverlapping(wide.as_ptr(), ptr, wide.len());
            let _ = GlobalUnlock(hmem);
            SetClipboardData(CF_UNICODETEXT_U32, HANDLE(hmem.0 as *mut c_void))
                .map_err(|e| format!("SetClipboardData failed: {e}"))?;
            Ok(())
        })();
        let _ = CloseClipboard();
        res
    }

    // Keep rich clipboard data intact. Use Unicode keystrokes for non-text formats.
    unsafe fn type_unicode(text: &str) -> Result<(), String> {
        use windows::Win32::UI::Input::KeyboardAndMouse::KEYEVENTF_UNICODE;
        let mut inputs = Vec::new();
        for unit in text.replace("\r\n", "\n").replace('\n', "\r").encode_utf16() {
            for flags in [KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP] {
                inputs.push(INPUT {
                    r#type: INPUT_KEYBOARD,
                    Anonymous: INPUT_0 { ki: KEYBDINPUT {
                        wScan: unit, dwFlags: flags, ..Default::default()
                    }},
                });
            }
        }
        if SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) != inputs.len() as u32 {
            return Err("Unicode input blocked".into());
        }
        Ok(())
    }

    fn send_ctrl_v() -> bool {
        let make_key = |vk: VIRTUAL_KEY, flags| INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: vk,
                    wScan: 0,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        };
        let inputs = [
            make_key(VK_CONTROL, Default::default()),
            make_key(VK_V, Default::default()),
            make_key(VK_V, KEYEVENTF_KEYUP),
            make_key(VK_CONTROL, KEYEVENTF_KEYUP),
        ];
        unsafe {
            SendInput(&inputs, std::mem::size_of::<INPUT>() as i32) == inputs.len() as u32
        }
    }

    if text.is_empty() {
        return Ok(());
    }

    unsafe {
        use windows::Win32::System::DataExchange::CountClipboardFormats;
        if private_mode {
            if !target.current() { return Err("Focus changed".into()); }
            return type_unicode(text);
        }
        let previous = read_clipboard_text();
        if !target.current() { return Err("Focus changed".into()); }
        if previous.is_none() || CountClipboardFormats() > 3 {
            return type_unicode(text);
        }
        write_clipboard_text(text)?;

        let sequence = windows::Win32::System::DataExchange::GetClipboardSequenceNumber();
        let sent = target.current() && send_ctrl_v();

        if let Some(prev) = previous {
            std::thread::spawn(move || {
                thread::sleep(Duration::from_millis(110));
                if windows::Win32::System::DataExchange::GetClipboardSequenceNumber() == sequence {
                    let _ = write_clipboard_text(&prev);
                }
            });
        }
        if !sent { return Err("Paste blocked".into()); }
    }

    Ok(())
}

#[cfg(windows)]
fn read_focused_fallback_wm_gettext() -> Option<String> {
    use windows::Win32::Foundation::{LPARAM, WPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{
        GetForegroundWindow, GetGUIThreadInfo, GetWindowThreadProcessId, SendMessageW,
        GUITHREADINFO, WM_GETTEXT, WM_GETTEXTLENGTH,
    };

    unsafe {
        let fg = GetForegroundWindow();
        if fg.0.is_null() {
            return None;
        }
        let tid = GetWindowThreadProcessId(fg, None);
        let mut gti = GUITHREADINFO {
            cbSize: std::mem::size_of::<GUITHREADINFO>() as u32,
            ..Default::default()
        };
        let target = if GetGUIThreadInfo(tid, &mut gti).is_ok() && !gti.hwndFocus.0.is_null() {
            gti.hwndFocus
        } else {
            fg
        };
        let len = SendMessageW(target, WM_GETTEXTLENGTH, WPARAM(0), LPARAM(0)).0 as usize;
        if len == 0 || len > 8192 {
            return None;
        }
        let mut buf = vec![0u16; len + 1];
        let copied = SendMessageW(
            target,
            WM_GETTEXT,
            WPARAM(buf.len()),
            LPARAM(buf.as_mut_ptr() as isize),
        )
        .0 as usize;
        let s = String::from_utf16_lossy(&buf[..copied.min(buf.len())]);
        if s.trim().is_empty() { None } else { Some(s) }
    }
}

#[cfg(windows)]
pub fn spawn_post_paste_learn(
    target: crate::focus::Target,
    pasted_text: String,
    pre_paste_text: Option<String>,
    app_profile: String,
) {
    if pasted_text.trim().is_empty() || pasted_text.len() > 2000 {
        return;
    }
    std::thread::spawn(move || {
        use windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow;

        let initial_fg = unsafe { GetForegroundWindow().0 as isize };
        if initial_fg == 0 || !target.current() {
            return;
        }
        let baseline = pre_paste_text.unwrap_or_default();
        let mut last_seen = String::new();

        for wait_secs in [3u64, 4u64, 7u64] {
            std::thread::sleep(std::time::Duration::from_secs(wait_secs));
            let cur_fg = unsafe { GetForegroundWindow().0 as isize };
            if cur_fg != initial_fg || !target.current() {
                return;
            }
            let current = crate::window_ctx::read_focused_text()
                .or_else(read_focused_fallback_wm_gettext)
                .unwrap_or_default();
            if !target.current() { return; }
            if current.trim().is_empty() || current == baseline || current == pasted_text {
                continue;
            }
            if !last_seen.is_empty() && current == last_seen {
                // User finished editing (stable across two polls) -> submit /learn
                break;
            }
            last_seen = current;
        }

        if last_seen.trim().is_empty() || last_seen == pasted_text || last_seen == baseline {
            return;
        }

        tauri::async_runtime::spawn(async move {
            let client = crate::local_client();
            let _ = client
                .post(crate::api("/learn")).bearer_auth(&crate::session().1)
                .json(&serde_json::json!({
                    "pasted_text": pasted_text,
                    "edited_text": last_seen,
                    "pre_paste_text": baseline,
                    "app_profile": app_profile
                }))
                .send()
                .await;
        });
    });
}

#[cfg(not(windows))]
pub fn paste_text_at_cursor(_text: &str) -> Result<(), String> {
    Ok(())
}

#[cfg(not(windows))]
pub fn spawn_post_paste_learn(
    _pasted_text: String,
    _pre_paste_text: Option<String>,
    _app_profile: String,
) {
}
