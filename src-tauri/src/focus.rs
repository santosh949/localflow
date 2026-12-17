//! Re-identify the original control rather than trusting a stale caret bit.
use windows::Win32::System::Com::*;
use windows::Win32::System::Ole::{
    SafeArrayDestroy, SafeArrayGetElement, SafeArrayGetLBound, SafeArrayGetUBound,
};
use windows::Win32::UI::Accessibility::{CUIAutomation, IUIAutomation};
use windows::Win32::UI::WindowsAndMessaging::GetForegroundWindow;

#[derive(Debug, PartialEq, Eq)]
pub struct Target {
    window: isize,
    control: Vec<i32>,
}

impl Target {
    pub fn capture() -> Option<Self> {
        unsafe {
            let window = GetForegroundWindow().0 as isize;
            if window == 0 { return None; }
            let init = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
            let result = (|| {
                let uia: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER).ok()?;
                let el = uia.GetFocusedElement().ok()?;
                if el.CurrentIsPassword().ok()?.as_bool() { return None; }
                let id = el.GetRuntimeId().ok()?;
                if id.is_null() { return None; }
                let control = (|| {
                    let lo = SafeArrayGetLBound(id, 1).ok()?;
                    let hi = SafeArrayGetUBound(id, 1).ok()?;
                    if !(0..128).contains(&hi.checked_sub(lo)?) { return None; }
                    let mut values = Vec::new();
                    for i in lo..=hi {
                        let mut item = 0i32;
                        SafeArrayGetElement(id, &i, (&mut item as *mut i32).cast()).ok()?;
                        values.push(item);
                    }
                    Some(values)
                })();
                let _ = SafeArrayDestroy(id);
                if GetForegroundWindow().0 as isize != window { return None; }
                Some(Self { window, control: control? })
            })();
            if init.is_ok() { CoUninitialize(); }
            result
        }
    }

    pub fn current(&self) -> bool {
        Self::capture().as_ref() == Some(self)
    }
}

#[test]
fn different_fields_and_windows_are_distinct() {
    let t = |window, id| Target { window, control: vec![id] };
    assert_ne!(t(1, 3), t(1, 4));
    assert_ne!(t(1, 3), t(2, 3));
    assert_eq!(t(1, 3), t(1, 3));
}
