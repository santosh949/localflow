#[cfg(windows)]
pub fn play_chime(start: bool) {
    use std::f32::consts::PI;
    use windows::core::PCWSTR;
    use windows::Win32::Media::Audio::{PlaySoundW, SND_MEMORY, SND_NODEFAULT, SND_SYNC};

    let freq = if start { 680.0f32 } else { 460.0f32 };
    let sample_rate = 16000u32;
    let total_samples = (sample_rate * 55) / 1000; // 55ms soft chime
    let data_bytes = total_samples * 2;
    let mut wav = Vec::with_capacity(44 + data_bytes as usize);
    wav.extend_from_slice(b"RIFF");
    wav.extend_from_slice(&(36 + data_bytes).to_le_bytes());
    wav.extend_from_slice(b"WAVEfmt ");
    wav.extend_from_slice(&16u32.to_le_bytes());
    wav.extend_from_slice(&1u16.to_le_bytes());
    wav.extend_from_slice(&1u16.to_le_bytes());
    wav.extend_from_slice(&sample_rate.to_le_bytes());
    wav.extend_from_slice(&(sample_rate * 2).to_le_bytes());
    wav.extend_from_slice(&2u16.to_le_bytes());
    wav.extend_from_slice(&16u16.to_le_bytes());
    wav.extend_from_slice(b"data");
    wav.extend_from_slice(&data_bytes.to_le_bytes());

    for i in 0..total_samples {
        let t = i as f32 / sample_rate as f32;
        let env = (PI * i as f32 / total_samples as f32).sin();
        let s = (2.0 * PI * freq * t).sin() * env * 0.16;
        let pcm = (s.clamp(-1.0, 1.0) * 32767.0) as i16;
        wav.extend_from_slice(&pcm.to_le_bytes());
    }

    std::thread::spawn(move || unsafe {
        let _ = PlaySoundW(
            PCWSTR(wav.as_ptr() as *const u16),
            None,
            SND_MEMORY | SND_NODEFAULT | SND_SYNC,
        );
    });
}

#[cfg(not(windows))]
pub fn play_chime(_start: bool) {}

#[cfg(windows)]
pub fn set_system_mute(mute: bool) -> Option<bool> {
    use windows::Win32::Media::Audio::Endpoints::IAudioEndpointVolume;
    use windows::Win32::Media::Audio::{eConsole, eRender, IMMDeviceEnumerator, MMDeviceEnumerator};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_ALL, COINIT_MULTITHREADED,
    };

    unsafe {
        let init = CoInitializeEx(None, COINIT_MULTITHREADED);
        let res = (|| -> Option<bool> {
            let enumerator: IMMDeviceEnumerator =
                CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL).ok()?;
            let device = enumerator.GetDefaultAudioEndpoint(eRender, eConsole).ok()?;
            let vol: IAudioEndpointVolume = device.Activate(CLSCTX_ALL, None).ok()?;
            let prev = vol.GetMute().ok()?.as_bool();
            if prev != mute {
                let _ = vol.SetMute(mute, std::ptr::null());
            }
            Some(prev)
        })();
        if init.is_ok() {
            CoUninitialize();
        }
        res
    }
}

#[cfg(not(windows))]
pub fn set_system_mute(_mute: bool) -> Option<bool> {
    None
}

#[cfg(windows)]
pub fn get_autostart_enabled() -> bool {
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    Command::new("reg")
        .args([
            "query",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
            "/v",
            "LocalFlow",
        ])
        .creation_flags(0x08000000)
        .output()
        .map(|o| o.status.success())
        .unwrap_or(false)
}

#[cfg(windows)]
pub fn set_autostart_enabled(enabled: bool) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    use std::process::Command;

    if enabled {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        let val = format!("\"{}\"", exe.display());
        let out = Command::new("reg")
            .args([
                "add",
                r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                "/v",
                "LocalFlow",
                "/t",
                "REG_SZ",
                "/d",
                &val,
                "/f",
            ])
            .creation_flags(0x08000000)
            .output()
            .map_err(|e| e.to_string())?;
        if !out.status.success() {
            return Err("Failed to set autostart registry key".to_string());
        }
    } else {
        let _ = Command::new("reg")
            .args([
                "delete",
                r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                "/v",
                "LocalFlow",
                "/f",
            ])
            .creation_flags(0x08000000)
            .output();
    }
    Ok(())
}

#[cfg(not(windows))]
pub fn get_autostart_enabled() -> bool {
    false
}

#[cfg(not(windows))]
pub fn set_autostart_enabled(_enabled: bool) -> Result<(), String> {
    Ok(())
}
