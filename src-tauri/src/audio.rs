use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use std::io::Cursor;
use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Emitter};

pub struct AudioRecorder {
    samples: Arc<Mutex<Vec<f32>>>,
    total_samples: Arc<Mutex<usize>>,
    input_sample_rate: u32,
    _stream: cpal::Stream,
}

impl AudioRecorder {
    pub fn start(app: AppHandle) -> Result<Self, String> {
        let host = cpal::default_host();
        let device = host
            .default_input_device()
            .ok_or_else(|| "No default microphone found".to_string())?;
        let supported = device
            .default_input_config()
            .map_err(|e| format!("Failed to query mic config: {e}"))?;

        let input_sample_rate = supported.sample_rate().0;
        let channels = supported.channels() as usize;
        let samples: Arc<Mutex<Vec<f32>>> = Arc::new(Mutex::new(Vec::with_capacity(16000 * 15)));
        let total_samples: Arc<Mutex<usize>> = Arc::new(Mutex::new(0));
        let buf_ref = Arc::clone(&samples);
        let tot_ref = Arc::clone(&total_samples);

        let stream = match supported.sample_format() {
            cpal::SampleFormat::F32 => device.build_input_stream(
                &supported.into(),
                move |data: &[f32], _| push_mono_f32(data, channels, &buf_ref, &tot_ref, &app),
                |err| eprintln!("audio error: {err}"),
                None,
            ),
            cpal::SampleFormat::I16 => device.build_input_stream(
                &supported.into(),
                move |data: &[i16], _| {
                    let converted: Vec<f32> = data.iter().map(|&s| s as f32 / 32768.0).collect();
                    push_mono_f32(&converted, channels, &buf_ref, &tot_ref, &app);
                },
                |err| eprintln!("audio error: {err}"),
                None,
            ),
            other => return Err(format!("Unsupported sample format: {other:?}")),
        }
        .map_err(|e| format!("Failed to start mic stream: {e}"))?;

        stream
            .play()
            .map_err(|e| format!("Failed to play mic stream: {e}"))?;

        Ok(Self {
            samples,
            total_samples,
            input_sample_rate,
            _stream: stream,
        })
    }

    pub fn clone_chunk_handle(&self) -> (Arc<Mutex<Vec<f32>>>, u32) {
        (Arc::clone(&self.samples), self.input_sample_rate)
    }

    pub fn drain_wav16k_on_silence(
        samples: &Arc<Mutex<Vec<f32>>>,
        src_rate: u32,
        min_ms: u32,
        max_ms: u32,
    ) -> Option<Vec<u8>> {
        let min_samples = (src_rate as usize * min_ms as usize) / 1000;
        let max_samples = (src_rate as usize * max_ms as usize) / 1000;
        let tail_len = (src_rate as usize * 200) / 1000; // 200ms sentence pause window

        let raw = {
            let mut guard = samples.lock().ok()?;
            if guard.len() < min_samples {
                return None;
            }
            let at_max = guard.len() >= max_samples;
            let tail_start = guard.len().saturating_sub(tail_len);
            let tail = &guard[tail_start..];
            let rms = if tail.is_empty() {
                0.0
            } else {
                (tail.iter().map(|s| s * s).sum::<f32>() / tail.len() as f32).sqrt()
            };
            if !at_max && rms >= 0.004 {
                return None; // Wait for natural pause between clauses
            }
            let overlap = ((src_rate as usize * 80) / 1000).min(guard.len());
            let keep_tail = guard[guard.len() - overlap..].to_vec();
            let drained = std::mem::take(&mut *guard);
            *guard = keep_tail;
            drained
        };
        let mono16k = resample_lanczos(&raw, src_rate, 16000);
        Some(encode_wav_pcm16(&mono16k, 16000))
    }

    pub fn stop_to_wav16k(self) -> (Vec<u8>, u64) {
        drop(self._stream);
        let raw = self.samples.lock().map(|mut g| std::mem::take(&mut *g)).unwrap_or_default();
        let total = self.total_samples.lock().map(|g| *g).unwrap_or(raw.len());
        let total_ms = ((total as f64 / self.input_sample_rate.max(1) as f64) * 1000.0) as u64;
        let mono16k = resample_lanczos(&raw, self.input_sample_rate, 16000);
        (encode_wav_pcm16(&mono16k, 16000), total_ms)
    }
}

fn push_mono_f32(
    data: &[f32],
    channels: usize,
    buf: &Arc<Mutex<Vec<f32>>>,
    tot: &Arc<Mutex<usize>>,
    app: &AppHandle,
) {
    let mut sum_sq = 0.0f32;
    let mut count = 0usize;
    if let Ok(mut guard) = buf.lock() {
        for frame in data.chunks(channels.max(1)) {
            let s = frame.iter().sum::<f32>() / frame.len().max(1) as f32;
            guard.push(s);
            sum_sq += s * s;
            count += 1;
        }
    }
    if count > 0 {
        if let Ok(mut tg) = tot.lock() {
            *tg += count;
        }
        let rms = (sum_sq / count as f32).sqrt();
        let _ = app.emit("audio-rms", serde_json::json!({ "rms": rms }));
    }
}

fn sinc(x: f64) -> f64 {
    if x.abs() < 1e-9 {
        1.0
    } else {
        let px = std::f64::consts::PI * x;
        px.sin() / px
    }
}

/// Anti-aliased Lanczos-3 resampler preserving high-frequency consonants when downsampling (e.g. 48k -> 16k).
fn resample_lanczos(input: &[f32], src_rate: u32, dst_rate: u32) -> Vec<f32> {
    if input.is_empty() || src_rate == dst_rate {
        return input.to_vec();
    }
    let ratio = src_rate as f64 / dst_rate as f64;
    let out_len = ((input.len() as f64) / ratio).round() as usize;
    let a = 3.0_f64;
    let scale = if ratio > 1.0 { 1.0 / ratio } else { 1.0 };
    let support = (a / scale).ceil() as isize;
    let mut out = Vec::with_capacity(out_len);

    for i in 0..out_len {
        let center = i as f64 * ratio;
        let left = (center.floor() as isize - support).max(0);
        let right = (center.ceil() as isize + support).min(input.len() as isize - 1);
        let mut sum = 0.0_f64;
        let mut norm = 0.0_f64;
        for j in left..=right {
            let dx = (j as f64 - center) * scale;
            if dx.abs() < a {
                let w = sinc(dx) * sinc(dx / a);
                sum += input[j as usize] as f64 * w;
                norm += w;
            }
        }
        out.push(if norm.abs() > 1e-9 { (sum / norm) as f32 } else { 0.0 });
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chunk_waits_for_pause_and_keeps_overlap() {
        let samples = Arc::new(Mutex::new(vec![0.02f32; 160000]));
        assert!(AudioRecorder::drain_wav16k_on_silence(&samples, 16000, 10000, 20000).is_none());
        samples.lock().unwrap().extend(vec![0.0; 3200]);
        let chunk = AudioRecorder::drain_wav16k_on_silence(&samples, 16000, 10000, 20000).unwrap();
        assert_eq!(chunk.len(), 44 + 163200 * 2);
        assert_eq!(samples.lock().unwrap().len(), 1280);
        *samples.lock().unwrap() = vec![0.1f32; 320000];
        assert!(AudioRecorder::drain_wav16k_on_silence(&samples, 16000, 10000, 20000).is_some());
    }

    #[test]
    fn lanczos_downsamples_48k_to_16k_cleanly() {
        let input: Vec<f32> = (0..4800).map(|i| (i as f32 * 0.05).sin() * 0.4).collect();
        let out = resample_lanczos(&input, 48000, 16000);
        assert_eq!(out.len(), 1600);
        assert!(out.iter().all(|s| s.is_finite() && s.abs() <= 0.6));
    }
}

fn encode_wav_pcm16(samples: &[f32], sample_rate: u32) -> Vec<u8> {
    let data_bytes = (samples.len() * 2) as u32;
    let mut out = Cursor::new(Vec::with_capacity(44 + data_bytes as usize));
    use std::io::Write;
    let _ = out.write_all(b"RIFF");
    let _ = out.write_all(&(36 + data_bytes).to_le_bytes());
    let _ = out.write_all(b"WAVEfmt ");
    let _ = out.write_all(&16u32.to_le_bytes());
    let _ = out.write_all(&1u16.to_le_bytes());
    let _ = out.write_all(&1u16.to_le_bytes());
    let _ = out.write_all(&sample_rate.to_le_bytes());
    let _ = out.write_all(&(sample_rate * 2).to_le_bytes());
    let _ = out.write_all(&2u16.to_le_bytes());
    let _ = out.write_all(&16u16.to_le_bytes());
    let _ = out.write_all(b"data");
    let _ = out.write_all(&data_bytes.to_le_bytes());
    for &s in samples {
        let pcm = (s.clamp(-1.0, 1.0) * 32767.0) as i16;
        let _ = out.write_all(&pcm.to_le_bytes());
    }
    out.into_inner()
}
