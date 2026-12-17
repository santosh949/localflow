#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AppProfile {
    Code,
    Chat,
    Email,
    Default,
}

impl AppProfile {
    pub fn as_str(&self) -> &'static str {
        match self {
            AppProfile::Code => "code",
            AppProfile::Chat => "chat",
            AppProfile::Email => "email",
            AppProfile::Default => "default",
        }
    }
}

#[derive(Debug, Clone)]
pub struct ForegroundContext {
    pub app_name: String,
    pub profile: AppProfile,
    pub has_text_caret: bool,
}

pub fn classify_app(process_name: &str, window_title: &str) -> AppProfile {
    let proc_lower = process_name.to_ascii_lowercase();
    let title_lower = window_title.to_ascii_lowercase();

    if proc_lower.contains("antigravity")
        || matches!(
            proc_lower.as_str(),
            "code.exe"
                | "cursor.exe"
                | "windsurf.exe"
                | "windowsterminal.exe"
                | "powershell.exe"
                | "pwsh.exe"
                | "cmd.exe"
                | "idea64.exe"
                | "pycharm64.exe"
        )
    {
        return AppProfile::Code;
    }

    if matches!(
        proc_lower.as_str(),
        "slack.exe" | "discord.exe" | "whatsapp.exe" | "ms-teams.exe" | "teams.exe" | "telegram.exe"
    ) || title_lower.contains("slack")
        || title_lower.contains("discord")
        || title_lower.contains("whatsapp")
    {
        return AppProfile::Chat;
    }

    if matches!(proc_lower.as_str(), "outlook.exe" | "olk.exe" | "winword.exe" | "thunderbird.exe")
        || title_lower.contains("gmail")
        || title_lower.contains("outlook")
        || title_lower.contains("google docs")
    {
        return AppProfile::Email;
    }

    AppProfile::Default
}

#[cfg(windows)]
fn uia_is_editable_focused() -> Option<bool> {
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, UIA_DocumentControlTypeId, UIA_EditControlTypeId,
    };

    unsafe {
        let init = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let res = (|| -> Option<bool> {
            let uia: IUIAutomation =
                CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).ok()?;
            let el = uia.GetFocusedElement().ok()?;
            let ct = el.CurrentControlType().ok()?;
            Some(ct == UIA_EditControlTypeId || ct == UIA_DocumentControlTypeId)
        })();
        if init.is_ok() {
            CoUninitialize();
        }
        res
    }
}

#[cfg(windows)]
pub fn read_focused_text() -> Option<String> {
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER,
        COINIT_APARTMENTTHREADED,
    };
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, IUIAutomationTextPattern, IUIAutomationValuePattern,
        UIA_TextPatternId, UIA_ValuePatternId,
    };

    unsafe {
        let init = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        let res = (|| -> Option<String> {
            let uia: IUIAutomation =
                CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).ok()?;
            let el = uia.GetFocusedElement().ok()?;
            if el.CurrentIsPassword().ok()?.as_bool() { return None; }
            if let Ok(tp) = el.GetCurrentPatternAs::<IUIAutomationTextPattern>(UIA_TextPatternId) {
                if let Ok(range) = tp.DocumentRange() {
                    if let Ok(bstr) = range.GetText(1500) {
                        return Some(bstr.to_string());
                    }
                }
            }
            if let Ok(vp) = el.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
            {
                if let Ok(bstr) = vp.CurrentValue() {
                    return Some(bstr.to_string());
                }
            }
            None
        })();
        if init.is_ok() {
            CoUninitialize();
        }
        res
    }
}

#[cfg(not(windows))]
pub fn read_focused_text() -> Option<String> {
    None
}

#[cfg(windows)]
pub fn detect_foreground_context() -> ForegroundContext {
    use std::path::Path;
    use windows::core::PWSTR;
    use windows::Win32::Foundation::{CloseHandle, MAX_PATH};
    use windows::Win32::System::Threading::{
        OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32,
        PROCESS_QUERY_LIMITED_INFORMATION,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetClassNameW, GetForegroundWindow, GetGUIThreadInfo, GetWindowTextW,
        GetWindowThreadProcessId, GUITHREADINFO,
    };

    unsafe {
        let hwnd = GetForegroundWindow();
        if hwnd.0.is_null() {
            return ForegroundContext {
                app_name: "unknown".to_string(),
                profile: AppProfile::Default,
                has_text_caret: false,
            };
        }

        let mut title_buf = [0u16; 512];
        let title_len = GetWindowTextW(hwnd, &mut title_buf);
        let title = String::from_utf16_lossy(&title_buf[..title_len.max(0) as usize]);

        let mut pid: u32 = 0;
        let tid = GetWindowThreadProcessId(hwnd, Some(&mut pid));
        let mut app_name = "unknown".to_string();

        // 1) Try UI Automation (works for Chrome, Electron, VS Code, Antigravity, Office, native)
        let mut has_text_caret = uia_is_editable_focused().unwrap_or(false);

        // 2) Fallback: Win32 caret / Edit class check
        if !has_text_caret {
            let mut gui = GUITHREADINFO {
                cbSize: std::mem::size_of::<GUITHREADINFO>() as u32,
                ..Default::default()
            };
            if GetGUIThreadInfo(tid, &mut gui).is_ok() {
                if !gui.hwndCaret.0.is_null() {
                    has_text_caret = true;
                } else if !gui.hwndFocus.0.is_null() {
                    let mut cls_buf = [0u16; 128];
                    let cls_len = GetClassNameW(gui.hwndFocus, &mut cls_buf);
                    let cls = String::from_utf16_lossy(&cls_buf[..cls_len.max(0) as usize]);
                    if cls.contains("Edit") || cls.contains("RichEdit") || cls.contains("Scintilla") {
                        has_text_caret = true;
                    }
                }
            }
        }

        if pid != 0 {
            if let Ok(handle) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) {
                let mut path_buf = [0u16; MAX_PATH as usize];
                let mut size = path_buf.len() as u32;
                if QueryFullProcessImageNameW(
                    handle,
                    PROCESS_NAME_WIN32,
                    PWSTR(path_buf.as_mut_ptr()),
                    &mut size,
                )
                .is_ok()
                {
                    let full = String::from_utf16_lossy(&path_buf[..size as usize]);
                    if let Some(fname) = Path::new(&full).file_name().and_then(|s| s.to_str()) {
                        app_name = fname.to_string();
                    }
                }
                let _ = CloseHandle(handle);
            }
        }

        let profile = classify_app(&app_name, &title);
        if matches!(profile, AppProfile::Code | AppProfile::Chat) {
            has_text_caret = true;
        }
        ForegroundContext {
            app_name,
            profile,
            has_text_caret,
        }
    }
}

#[cfg(not(windows))]
pub fn detect_foreground_context() -> ForegroundContext {
    ForegroundContext {
        app_name: "unknown".to_string(),
        profile: AppProfile::Default,
        has_text_caret: true,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_processes_and_titles_to_profiles() {
        assert_eq!(classify_app("Code.exe", "main.rs - VS Code"), AppProfile::Code);
        assert_eq!(classify_app("Discord.exe", "#general"), AppProfile::Chat);
        assert_eq!(classify_app("chrome.exe", "Inbox - Gmail"), AppProfile::Email);
        assert_eq!(classify_app("notepad.exe", "Untitled"), AppProfile::Default);
    }
}
