"""Local Speech-to-Text engine: faster-whisper (CUDA GPU or CPU-friendly) with idle unload."""

import gc
import os
import time
from pathlib import Path
import numpy as np


def default_models_dir() -> Path:
    """Return the model storage directory under %LOCALAPPDATA%/LocalFlow/models."""
    local_app = os.environ.get("LOCALAPPDATA")
    base = Path(local_app) / "LocalFlow" / "models" if local_app else Path.home() / ".localflow" / "models"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _register_nvidia_dlls() -> None:
    """Ensure pip-installed nvidia-cublas / nvidia-cudnn DLLs are discoverable on Windows."""
    if os.name != "nt":
        return
    try:
        import nvidia.cublas
        import nvidia.cudnn

        for pkg in (nvidia.cublas, nvidia.cudnn):
            for base in getattr(pkg, "__path__", []):
                bin_dir = Path(base) / "bin"
                if bin_dir.exists():
                    os.add_dll_directory(str(bin_dir))
                    os.environ["PATH"] = f"{bin_dir};{os.environ.get('PATH', '')}"
    except Exception:
        pass


class ParakeetSttEngine:
    """Fast local English STT using faster-whisper with auto GPU/CPU sizing and idle unload."""

    def __init__(self, model_name: str = "distil-large-v3") -> None:
        self.model_name = model_name
        self.provider = "cpu"
        self._model = None
        self.last_used_at: float = 0.0

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def unload(self) -> None:
        """Free GPU VRAM / system RAM when idle."""
        if self._model is not None:
            self._model = None
            gc.collect()

    def load(self) -> None:
        """Load distil-large-v3 on CUDA, or lighter distil-small.en on CPU-only/low-end PCs."""
        _register_nvidia_dlls()
        from faster_whisper import WhisperModel

        cache_dir = str(default_models_dir() / "faster-whisper")
        try:
            import ctranslate2
            if not ctranslate2.get_cuda_device_count():
                raise RuntimeError("CUDA unavailable")
            if os.name == "nt":
                import ctypes
                ctypes.WinDLL("cublas64_12.dll")
                ctypes.WinDLL("cudnn64_9.dll")
            self._model = WhisperModel(
                self.model_name,
                device="cuda",
                compute_type="int8_float16",
                download_root=cache_dir,
            )
            self.provider = "faster-whisper:cuda"
            self._check_cuda()
            self.last_used_at = time.monotonic()
            return
        except Exception:
            self.unload()
            # No NVIDIA GPU / CUDA -> use lighter distil-small.en (~300MB RAM, <1s on CPU)
            cpu_model = "distil-small.en"
            self._model = WhisperModel(
                cpu_model,
                device="cpu",
                compute_type="int8",
                download_root=cache_dir,
            )
            self.provider = f"faster-whisper:cpu:{cpu_model}"
            self.last_used_at = time.monotonic()

    def _check_cuda(self) -> None:
        # Some CUDA library failures are delayed until the first decoder iteration.
        frames = np.zeros(6400, dtype=np.float32)
        segments, _ = self._model.transcribe(frames, language="en", beam_size=1, vad_filter=False)
        list(segments)

    def warmup(self) -> None:
        """Run a tiny 0.4s silent pass so CTranslate2/cuDNN CUDA kernels pre-compile before first dictation."""
        if self._model is None:
            self.load()
        assert self._model is not None
        if self.provider.endswith(":cuda"):
            return
        dummy = np.zeros(6400, dtype=np.float32)
        try:
            segs, _ = self._model.transcribe(
                dummy,
                language="en",
                beam_size=1,
                best_of=1,
                vad_filter=False,
                without_timestamps=False,
            )
            for _ in segs:
                pass
        except Exception:
            pass

    def transcribe(
        self,
        pcm: np.ndarray,
        sample_rate: int = 16000,
        initial_prompt: str | None = None,
        hotwords: str | None = None,
    ) -> str:
        """Transcribe 16 kHz mono float32 PCM into raw English text."""
        if pcm.size == 0:
            return ""
        # Skip STT if audio has virtually no speech energy (prevents "Thank you." hallucinations on silence)
        rms = float(np.sqrt(np.mean(np.square(pcm.astype(np.float32, copy=False)))))
        if rms < 0.006:
            return ""
        if self._model is None:
            self.load()
        assert self._model is not None
        self.last_used_at = time.monotonic()

        segments, _ = self._model.transcribe(
            pcm.astype(np.float32, copy=False),
            language="en",
            beam_size=2,
            best_of=1,
            vad_filter=False,
            condition_on_previous_text=False,
            repetition_penalty=1.05,
            no_repeat_ngram_size=3,
            no_speech_threshold=0.5,
            without_timestamps=False,
            # The small English decoder can truncate speech when fed transcript history.
            initial_prompt=None if ":cpu:" in self.provider else initial_prompt,
            hotwords=hotwords,
        )
        kept = []
        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            if getattr(seg, "no_speech_prob", 0.0) > 0.5:
                continue
            if text.lower().strip(".!? ") in {"thank you", "thanks for watching", "thank you for watching", "bye"} and rms < 0.015:
                continue
            kept.append(text)
        return " ".join(kept).strip()
