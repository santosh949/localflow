"""Voice Activity Detection & silence trimming for LocalFlow."""

from pathlib import Path
import numpy as np


class SileroVadTrimmer:
    """Trims leading/trailing silence using sherpa-onnx Silero VAD or RMS energy fallback."""

    def __init__(self, model_path: Path | None = None, sample_rate: int = 16000) -> None:
        self.sample_rate = sample_rate
        self.model_path = model_path
        self._vad = None
        if model_path and model_path.exists():
            try:
                import sherpa_onnx

                config = sherpa_onnx.VadModelConfig()
                config.silero_vad.model = str(model_path)
                config.silero_vad.threshold = 0.25
                config.silero_vad.min_silence_duration = 0.50
                config.silero_vad.min_speech_duration = 0.08
                config.sample_rate = sample_rate
                self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
            except Exception:
                self._vad = None

    def trim(self, pcm: np.ndarray, pad_ms: int = 160) -> np.ndarray:
        """Return speech-containing audio with small padding, or empty array if only silence."""
        if pcm.size == 0:
            return pcm

        audio = pcm.astype(np.float32, copy=False)
        if self._vad is not None:
            return self._trim_with_silero(audio)
        return self._trim_with_rms(audio, pad_ms=pad_ms)

    def _trim_with_silero(self, audio: np.ndarray) -> np.ndarray:
        assert self._vad is not None
        self._vad.reset()
        window = 512
        segments: list[np.ndarray] = []
        for idx in range(0, len(audio), window):
            chunk = audio[idx : idx + window]
            if len(chunk) < window:
                chunk = np.pad(chunk, (0, window - len(chunk)))
            self._vad.accept_waveform(chunk)
            while not self._vad.empty():
                seg = self._vad.front
                segments.append(np.asarray(seg.samples, dtype=np.float32))
                self._vad.pop()
        self._vad.flush()
        while not self._vad.empty():
            seg = self._vad.front
            segments.append(np.asarray(seg.samples, dtype=np.float32))
            self._vad.pop()

        if not segments:
            return np.array([], dtype=np.float32)
        if len(segments) == 1:
            return segments[0]
        # Pad 180ms silence between VAD chunks so fast speech word boundaries don't smear together
        gap = np.zeros(int(0.18 * self.sample_rate), dtype=np.float32)
        spaced: list[np.ndarray] = []
        for idx, seg in enumerate(segments):
            if idx > 0:
                spaced.append(gap)
            spaced.append(seg)
        return np.concatenate(spaced)

    def _trim_with_rms(self, audio: np.ndarray, pad_ms: int = 160) -> np.ndarray:
        frame_len = max(1, int(self.sample_rate * 0.02))  # 20 ms
        n_frames = len(audio) // frame_len
        if n_frames == 0:
            return audio if float(np.sqrt(np.mean(audio**2))) > 0.004 else np.array([], dtype=np.float32)

        trimmed = audio[: n_frames * frame_len].reshape(n_frames, frame_len)
        rms = np.sqrt(np.mean(trimmed**2, axis=1))
        active = np.where(rms > 0.005)[0]
        if active.size == 0:
            return np.array([], dtype=np.float32)

        pad_frames = max(1, pad_ms // 20)
        start = max(0, int(active[0]) - pad_frames) * frame_len
        end = min(len(audio), (int(active[-1]) + 1 + pad_frames) * frame_len)
        return audio[start:end]
