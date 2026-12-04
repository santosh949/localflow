"""FastAPI localhost server for LocalFlow STT + AI formatting."""

import asyncio
import difflib
import io
import os
import re
import socket
import subprocess
import time
import wave
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import numpy as np
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from formatter import TextFormatter
from prompts import AppProfile
from storage import LocalFlowStorage
from stt import ParakeetSttEngine, default_models_dir
from vad import SileroVadTrimmer

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

storage = LocalFlowStorage()
vad = SileroVadTrimmer(model_path=default_models_dir() / "silero_vad.onnx")
stt = ParakeetSttEngine()
formatter = TextFormatter(storage=storage)
_STREAM_SESSIONS: dict[str, dict[int, str]] = {}


IDLE_UNLOAD_SECONDS = 300  # 5 minutes


async def _idle_unload_loop() -> None:
    while True:
        await asyncio.sleep(30)
        if stt.is_loaded and (time.monotonic() - stt.last_used_at) > IDLE_UNLOAD_SECONDS:
            stt.unload()


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        stt.load()
    except FileNotFoundError:
        pass
    task = asyncio.create_task(_idle_unload_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="LocalFlow Sidecar", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class DictionaryEntryIn(BaseModel):
    spoken_form: str
    written_form: str


class SnippetEntryIn(BaseModel):
    trigger_phrase: str
    expansion_text: str


class FormatTextIn(BaseModel):
    text: str
    app_profile: AppProfile = "default"
    raw_mode: bool = False
    prefer_local: bool = False


class LearnCorrectionIn(BaseModel):
    pasted_text: str
    edited_text: str


class GroqKeysIn(BaseModel):
    groq_api_key: str = ""
    groq_api_key_2: str = ""


def extract_word_corrections(pasted: str, edited: str) -> list[tuple[str, str]]:
    """Extract 1-2 word manual corrections using word-level SequenceMatcher."""
    old_words = re.findall(r"[A-Za-z0-9']+", pasted)
    new_words = re.findall(r"[A-Za-z0-9']+", edited)
    if not old_words or not new_words or len(old_words) > 120:
        return []

    sm = difflib.SequenceMatcher(None, [w.lower() for w in old_words], [w.lower() for w in new_words])
    if sm.ratio() < 0.75 or abs(len(old_words) - len(new_words)) > 2:
        return []
    learned: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and 1 <= (i2 - i1) <= 2 and 1 <= (j2 - j1) <= 2:
            spoken = " ".join(old_words[i1:i2])
            written = " ".join(new_words[j1:j2])
            if spoken.lower() != written.lower() and len(spoken) >= 2:
                learned.append((spoken, written))
    return learned


def _encode_pcm16k_to_wav(pcm: np.ndarray) -> bytes:
    """Encode float32 [-1, 1] mono 16 kHz PCM into 16-bit WAV bytes."""
    clipped = np.clip(pcm, -1.0, 1.0)
    int16_pcm = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(int16_pcm.tobytes())
    return buf.getvalue()


def _groq_stt_transcribe(pcm: np.ndarray, initial_prompt: str) -> str | None:
    """Transcribe via Groq whisper-large-v3-turbo; returns None on failure/no key."""
    rms = float(np.sqrt(np.mean(np.square(pcm.astype(np.float32, copy=False)))))
    if rms < 0.006:
        return ""
    keys = [k for k in (getattr(formatter, "groq_api_key", ""), getattr(formatter, "groq_api_key_2", "")) if k]
    if not keys:
        return None
    import httpx
    wav_bytes = _encode_pcm16k_to_wav(pcm)
    for key in keys:
        try:
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {key}"},
                    data={
                        "model": "whisper-large-v3-turbo",
                        "language": "en",
                        "prompt": initial_prompt[:800],
                    },
                    files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                )
                if resp.status_code == 200:
                    return str(resp.json().get("text", "")).strip()
        except Exception:
            continue
    return None


def decode_wav_to_pcm16k(wav_bytes: bytes) -> np.ndarray:
    """Decode 16-bit mono WAV bytes into float32 numpy array in [-1, 1]."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise ValueError("Expected mono 16-bit PCM WAV audio")
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


@app.get("/health")
def health():
    return {
        "status": "ok",
        "stt_loaded": stt.is_loaded,
        "stt_provider": stt.provider,
        "groq_configured": bool(formatter.groq_api_key or os.environ.get("GROQ_API_KEY")),
        "ollama_model": formatter.ollama_model,
    }


@app.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    app_name: str = Form("unknown"),
    app_profile: AppProfile = Form("default"),
    raw_mode: bool = Form(False),
    prefer_local: bool = Form(False),
    total_audio_ms: int = Form(0),
):
    t0 = time.perf_counter()
    wav_bytes = await audio.read()
    try:
        pcm = decode_wav_to_pcm16k(wav_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    trimmed = vad.trim(pcm)
    if trimmed.size == 0:
        return {"raw_text": "", "formatted_text": "", "latency_ms": 0, "formatter_used": "silence"}

    audio_ms = int((len(trimmed) / 16000.0) * 1000)

    try:
        dict_terms = [d["written_form"] for d in storage.list_dictionary()[:25]]
        base_terms = ["Groq API", "LocalFlow", "Tauri", "Rust", "Python", "FastAPI", "Ollama", "CUDA"]
        prompt_hint = ", ".join(dict.fromkeys(base_terms + dict_terms))
        raw_text = None if prefer_local else _groq_stt_transcribe(trimmed, prompt_hint)
        if raw_text is None:
            raw_text = stt.transcribe(trimmed, initial_prompt=prompt_hint)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    formatted_text, formatter_used = await formatter.format_text(
        raw_text, app_profile=app_profile, raw_mode=raw_mode, prefer_local=prefer_local
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    if formatted_text:
        storage.add_history(
            app_name=app_name,
            app_profile=app_profile,
            raw_text=raw_text,
            formatted_text=formatted_text,
            latency_ms=latency_ms,
            formatter_used=formatter_used,
            audio_ms=total_audio_ms or audio_ms,
        )

    return {
        "raw_text": raw_text,
        "formatted_text": formatted_text,
        "latency_ms": latency_ms,
        "formatter_used": formatter_used,
    }


def _transcribe_wav_bytes(wav_bytes: bytes, prev_context: str = "") -> tuple[str, int]:
    pcm = decode_wav_to_pcm16k(wav_bytes)
    trimmed = vad.trim(pcm)
    if trimmed.size == 0:
        return "", 0
    audio_ms = int((len(trimmed) / 16000.0) * 1000)
    dict_terms = [d["written_form"] for d in storage.list_dictionary()[:25]]
    base_terms = ["Groq API", "LocalFlow", "Tauri", "Rust", "Python", "FastAPI", "Ollama", "CUDA"]
    prompt_hint = ", ".join(dict.fromkeys(base_terms + dict_terms))
    if prev_context.strip():
        prompt_hint = f"{prompt_hint}. {prev_context.strip()[-250:]}"
    raw_text = _groq_stt_transcribe(trimmed, prompt_hint)
    if raw_text is None:
        raw_text = stt.transcribe(trimmed, initial_prompt=prompt_hint)
    return raw_text, audio_ms


@app.post("/stream/start")
async def stream_start():
    await formatter.prewarm()
    return {"ok": True}


@app.post("/stream/chunk")
async def stream_chunk(
    session_id: str = Form(...),
    chunk_index: int = Form(...),
    audio: UploadFile = File(...),
):
    wav_bytes = await audio.read()
    sess = _STREAM_SESSIONS.setdefault(session_id, {})
    prev_context = " ".join(sess[k] for k in sorted(sess.keys()) if k < chunk_index and sess[k])
    try:
        text, _ = _transcribe_wav_bytes(wav_bytes, prev_context=prev_context)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if text:
        sess[chunk_index] = text
    return {"ok": True, "text": text}


@app.post("/stream/finish")
async def stream_finish(
    session_id: str = Form(...),
    app_name: str = Form("unknown"),
    app_profile: AppProfile = Form("default"),
    raw_mode: bool = Form(False),
    prefer_local: bool = Form(False),
    total_audio_ms: int = Form(0),
    audio: UploadFile | None = File(None),
):
    t0 = time.perf_counter()
    chunks = _STREAM_SESSIONS.pop(session_id, {})
    ordered = [chunks[k] for k in sorted(chunks.keys()) if chunks[k]]
    prev_context = " ".join(ordered)
    tail_text = ""
    tail_ms = 0
    if audio is not None:
        wav_bytes = await audio.read()
        if len(wav_bytes) > 44:
            try:
                tail_text, tail_ms = _transcribe_wav_bytes(wav_bytes, prev_context=prev_context)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    if tail_text:
        ordered.append(tail_text)
    raw_text = " ".join(ordered).strip()

    if not raw_text:
        return {"raw_text": "", "formatted_text": "", "latency_ms": 0, "formatter_used": "silence"}

    formatted_text, formatter_used = await formatter.format_text(
        raw_text, app_profile=app_profile, raw_mode=raw_mode, prefer_local=prefer_local
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    if formatted_text:
        storage.add_history(
            app_name=app_name,
            app_profile=app_profile,
            raw_text=raw_text,
            formatted_text=formatted_text,
            latency_ms=latency_ms,
            formatter_used=formatter_used,
            audio_ms=total_audio_ms or tail_ms,
        )

    return {
        "raw_text": raw_text,
        "formatted_text": formatted_text,
        "latency_ms": latency_ms,
        "formatter_used": formatter_used,
    }


@app.post("/format")
async def format_only(body: FormatTextIn):
    t0 = time.perf_counter()
    formatted, used = await formatter.format_text(
        body.text, app_profile=body.app_profile, raw_mode=body.raw_mode, prefer_local=body.prefer_local
    )
    return {
        "formatted_text": formatted,
        "formatter_used": used,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }


@app.get("/history")
def get_history(limit: int = 50, q: str = ""):
    return {"items": storage.list_history(limit=limit, query=q)}


_STOP_WORDS = {
    "the", "and", "to", "of", "a", "in", "is", "it", "you", "that", "for", "on", "with", "this",
    "i", "be", "as", "are", "was", "have", "or", "at", "by", "not", "but", "if", "so", "do",
    "we", "can", "my", "me", "just", "from", "all", "what", "when", "how", "will", "like", "an",
    "there", "their", "then", "also", "only", "its", "it's", "i'm", "am", "now", "about", "more",
}


@app.get("/analytics")
def get_analytics():
    items = storage.list_history(limit=2000)
    today = datetime.now().date()
    days_back = 111  # 16 weeks (112 days)
    start_day = today - timedelta(days=days_back)

    daily_words: dict[str, int] = {}
    word_counter: Counter[str] = Counter()
    app_words: Counter[str] = Counter()
    formatter_counts: Counter[str] = Counter()
    intent_counts: Counter[str] = Counter()
    hour_counts: Counter[int] = Counter()

    total_words = 0
    wpm_words = 0
    wpm_audio_ms = 0

    for row in items:
        text = row.get("formatted_text", "")
        words = re.findall(r"[A-Za-z0-9']+", text)
        wc = len(words)
        total_words += wc

        try:
            dt = datetime.fromisoformat(row["created_at"]).astimezone()
            day_key = dt.date().isoformat()
            daily_words[day_key] = daily_words.get(day_key, 0) + wc
            hour_counts[dt.hour] += 1
        except Exception:
            pass

        for w in words:
            wl = w.lower().strip("'")
            if len(wl) >= 3 and wl not in _STOP_WORDS:
                word_counter[wl] += 1

        app_words[row.get("app_profile", "default")] += wc
        fmt = row.get("formatter_used", "unknown").split(":")[0]
        formatter_counts[fmt] += 1

        tl = text.lower()
        if "\n1." in text or "\n- " in text:
            intent_counts["Lists & Tasks"] += 1
        elif text.strip().endswith("?"):
            intent_counts["Questions"] += 1
        elif row.get("app_profile") == "code" or any(
            k in tl for k in ("build ", "create ", "fix ", "explain ", "implement ", "add ", "feature")
        ):
            intent_counts["AI Prompts & Code"] += 1
        else:
            intent_counts["Messages & Notes"] += 1

        ams = int(row.get("audio_ms") or 0)
        if ams >= 500 and wc > 0:
            wpm_words += wc
            wpm_audio_ms += ams

    heatmap = []
    for i in range(days_back + 1):
        d = start_day + timedelta(days=i)
        ds = d.isoformat()
        heatmap.append({"date": ds, "words": daily_words.get(ds, 0)})

    avg_wpm = round((wpm_words / (wpm_audio_ms / 60000.0))) if wpm_audio_ms > 0 else 0
    peak_hour = hour_counts.most_common(1)[0][0] if hour_counts else None

    return {
        "total_dictations": len(items),
        "total_words": total_words,
        "avg_wpm": avg_wpm,
        "peak_hour": peak_hour,
        "heatmap": heatmap,
        "top_words": [{"word": w, "count": c} for w, c in word_counter.most_common(12)],
        "app_breakdown": [{"profile": p, "words": c} for p, c in app_words.most_common()],
        "formatter_split": [{"engine": k, "count": v} for k, v in formatter_counts.most_common()],
        "intent_breakdown": [{"intent": k, "count": v} for k, v in intent_counts.most_common()],
    }


@app.get("/dictionary")
def get_dictionary():
    return {"items": storage.list_dictionary()}


@app.post("/dictionary")
def add_dictionary(entry: DictionaryEntryIn):
    storage.upsert_dictionary(entry.spoken_form, entry.written_form)
    return {"ok": True}


@app.delete("/dictionary/{entry_id}")
def remove_dictionary(entry_id: int):
    storage.delete_dictionary(entry_id)
    return {"ok": True}


@app.get("/snippets")
def get_snippets():
    return {"items": storage.list_snippets()}


@app.post("/snippets")
def add_snippet(entry: SnippetEntryIn):
    storage.upsert_snippet(entry.trigger_phrase, entry.expansion_text)
    return {"ok": True}


@app.delete("/snippets/{entry_id}")
def remove_snippet(entry_id: int):
    storage.delete_snippet(entry_id)
    return {"ok": True}


@app.get("/config")
def get_config():
    def _mask(k: str) -> str:
        if not k:
            return ""
        return f"{k[:6]}...{k[-4:]}" if len(k) > 12 else "configured"

    return {
        "has_key_1": bool(formatter.groq_api_key),
        "has_key_2": bool(formatter.groq_api_key_2),
        "key_1_masked": _mask(formatter.groq_api_key),
        "key_2_masked": _mask(formatter.groq_api_key_2),
    }


@app.post("/config")
def save_config(body: GroqKeysIn):
    formatter.save_keys(body.groq_api_key, body.groq_api_key_2)
    return {"ok": True, "has_key_1": bool(formatter.groq_api_key), "has_key_2": bool(formatter.groq_api_key_2)}


@app.post("/learn")
def learn_corrections(body: LearnCorrectionIn):
    pairs = extract_word_corrections(body.pasted_text, body.edited_text)
    promoted: list[dict[str, str]] = []
    candidates: list[dict[str, str]] = []
    for spoken, written in pairs:
        if storage.record_candidate(spoken, written, threshold=2):
            promoted.append({"spoken": spoken, "written": written})
        else:
            candidates.append({"spoken": spoken, "written": written})
    return {"learned": promoted, "candidates": candidates}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
