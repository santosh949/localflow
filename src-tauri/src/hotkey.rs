use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::mpsc::Sender;

/// Active virtual key code (default 165 = VK_RMENU / Right Alt).
pub static ACTIVE_HOTKEY_VK: AtomicU32 = AtomicU32::new(165);

pub fn set_active_hotkey_vk(vk: u32) {
    ACTIVE_HOTKEY_VK.store(vk, Ordering::Relaxed);
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HotkeyEvent {
    StartListening,
    StopListening,
    CancelListening,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TriggerState {
    Idle,
    PttHeld,
    ToggleActive,
}

/// Pure state machine for Push-to-Talk (hold Right Alt) + Double-Tap Toggle.
pub struct HotkeyStateMachine {
    pub state: TriggerState,
    last_release_ms: u64,
    press_start_ms: u64,
}

impl HotkeyStateMachine {
    pub fn new() -> Self {
        Self {
            state: TriggerState::Idle,
            last_release_ms: 0,
            press_start_ms: 0,
        }
    }

    pub fn on_key_down(&mut self, now_ms: u64) -> Option<HotkeyEvent> {
        match self.state {
            TriggerState::Idle => {
                self.press_start_ms = now_ms;
                // Double-tap within 260ms enters hands-free ToggleActive
                if self.last_release_ms > 0 && now_ms.saturating_sub(self.last_release_ms) <= 260 {
                    self.state = TriggerState::ToggleActive;
                } else {
                    self.state = TriggerState::PttHeld;
                }
                Some(HotkeyEvent::StartListening)
            }
            TriggerState::ToggleActive => {
                self.state = TriggerState::Idle;
                self.last_release_ms = 0;
                Some(HotkeyEvent::StopListening)
            }
            TriggerState::PttHeld => None,
        }
    }

    pub fn on_key_up(&mut self, now_ms: u64) -> Option<HotkeyEvent> {
        match self.state {
            TriggerState::PttHeld => {
                self.state = TriggerState::Idle;
                self.last_release_ms = now_ms;
                Some(HotkeyEvent::StopListening)
            }
            TriggerState::ToggleActive | TriggerState::Idle => None,
        }
    }

    pub fn on_escape(&mut self) -> Option<HotkeyEvent> {
        match self.state {
            TriggerState::PttHeld | TriggerState::ToggleActive => {
                self.state = TriggerState::Idle;
                self.last_release_ms = 0;
                Some(HotkeyEvent::CancelListening)
            }
            TriggerState::Idle => None,
        }
    }
}

// Escape also invalidates in-flight requests after key release.
static ESCAPE_GENERATION: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub fn generation() -> u64 {
    ESCAPE_GENERATION.load(Ordering::Acquire)
}

pub async fn wait_for_escape(start: u64) {
    while generation() == start {
        tokio::time::sleep(std::time::Duration::from_millis(25)).await;
    }
}

#[cfg(windows)]
pub fn spawn_hotkey_listener(tx: Sender<HotkeyEvent>) {
    use std::sync::{Mutex, OnceLock};
    use std::time::{SystemTime, UNIX_EPOCH};
    use windows::Win32::Foundation::{LPARAM, LRESULT, WPARAM};
    use windows::Win32::UI::WindowsAndMessaging::{
        CallNextHookEx, DispatchMessageW, GetMessageW, SetWindowsHookExW, TranslateMessage,
        HHOOK, KBDLLHOOKSTRUCT, MSG, WH_KEYBOARD_LL, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN,
        WM_SYSKEYUP,
    };

    struct HookCtx {
        tx: Sender<HotkeyEvent>,
        sm: HotkeyStateMachine,
    }

    static HOOK_CTX: OnceLock<Mutex<HookCtx>> = OnceLock::new();
    let _ = HOOK_CTX.set(Mutex::new(HookCtx {
        tx,
        sm: HotkeyStateMachine::new(),
    }));

    fn now_millis() -> u64 {
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis() as u64)
            .unwrap_or(0)
    }

    unsafe extern "system" fn ll_keyboard_proc(
        code: i32,
        wparam: WPARAM,
        lparam: LPARAM,
    ) -> LRESULT {
        if code >= 0 {
            let kb = &*(lparam.0 as *const KBDLLHOOKSTRUCT);
            let msg = wparam.0 as u32;
            if kb.vkCode == 0x1B && (msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN) {
                ESCAPE_GENERATION.fetch_add(1, Ordering::Release);
                if let Some(lock) = HOOK_CTX.get() {
                    if let Ok(mut ctx) = lock.lock() {
                        if let Some(event) = ctx.sm.on_escape() {
                            let _ = ctx.tx.send(event);
                        }
                    }
                }
            } else if kb.vkCode == ACTIVE_HOTKEY_VK.load(Ordering::Relaxed) {
                let now = now_millis();
                if let Some(lock) = HOOK_CTX.get() {
                    if let Ok(mut ctx) = lock.lock() {
                        let ev = match msg {
                            WM_KEYDOWN | WM_SYSKEYDOWN => ctx.sm.on_key_down(now),
                            WM_KEYUP | WM_SYSKEYUP => ctx.sm.on_key_up(now),
                            _ => None,
                        };
                        if let Some(event) = ev {
                            let _ = ctx.tx.send(event);
                        }
                    }
                }
            }
        }
        CallNextHookEx(HHOOK::default(), code, wparam, lparam)
    }

    std::thread::spawn(move || unsafe {
        let hook = SetWindowsHookExW(WH_KEYBOARD_LL, Some(ll_keyboard_proc), None, 0);
        if let Err(e) = hook {
            eprintln!("Failed to install keyboard hook: {e}");
            return;
        }
        let mut msg = MSG::default();
        while GetMessageW(&mut msg, None, 0, 0).into() {
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    });
}

#[cfg(not(windows))]
pub fn spawn_hotkey_listener(_tx: Sender<HotkeyEvent>) {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn push_to_talk_hold_and_release() {
        let mut sm = HotkeyStateMachine::new();
        assert_eq!(sm.on_key_down(1000), Some(HotkeyEvent::StartListening));
        assert_eq!(sm.on_key_down(1050), None); // key repeat ignored
        assert_eq!(sm.on_key_up(1800), Some(HotkeyEvent::StopListening));
        assert_eq!(sm.state, TriggerState::Idle);
    }

    #[test]
    fn double_tap_enters_and_exits_toggle_mode() {
        let mut sm = HotkeyStateMachine::new();
        assert_eq!(sm.on_key_down(1000), Some(HotkeyEvent::StartListening));
        assert_eq!(sm.on_key_up(1100), Some(HotkeyEvent::StopListening));
        assert_eq!(sm.on_key_down(1300), Some(HotkeyEvent::StartListening));
        assert_eq!(sm.state, TriggerState::ToggleActive);
        assert_eq!(sm.on_key_up(1380), None);
        assert_eq!(sm.on_key_down(3000), Some(HotkeyEvent::StopListening));
        assert_eq!(sm.state, TriggerState::Idle);
    }
}

#[tokio::test]
async fn escape_interrupts_pending_processing() {
    let before = generation();
    let cancel = async {
        tokio::time::sleep(std::time::Duration::from_millis(5)).await;
        ESCAPE_GENERATION.fetch_add(1, Ordering::Release);
    };
    let (_, result) = tokio::join!(cancel, tokio::time::timeout(
        std::time::Duration::from_secs(1), wait_for_escape(before)));
    assert!(result.is_ok());
    assert_ne!(before, generation());
}
