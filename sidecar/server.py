"""FastAPI localhost server for LocalFlow STT + AI formatting."""

import asyncio
import secrets
from fastapi.responses import JSONResponse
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


TOKEN = os.environ.pop("LOCALFLOW_TOKEN", "") or secrets.token_hex(32)
_LAST_SEEN: dict[str, float] = {}
_CANCELLED: dict[str, float] = {}


def check_cancelled(sid: str):
    if sid in _CANCELLED:
        raise HTTPException(409, "Dictation cancelled")



def discard_session(sid: str):
    _LAST_SEEN.pop(sid, None)
    return _STREAM_SESSIONS.pop(sid, {})


def expire_sessions():
    for sid, stamp in list(_CANCELLED.items()):
        if time.monotonic() - stamp > 600:
            _CANCELLED.pop(sid, None)
    for sid, stamp in list(_LAST_SEEN.items()):
        if time.monotonic() - stamp > 600:
            discard_session(sid)


IDLE_UNLOAD_SECONDS = 300  # 5 minutes
_LOAD_TASK: asyncio.Task | None = None
_ENGINE = asyncio.Lock()


async def _background_load_stt() -> None:
    try:
        await asyncio.to_thread(stt.load)
        await asyncio.to_thread(stt.warmup)
    except FileNotFoundError:
        pass
    except Exception:
        pass


async def _ensure_stt_loaded() -> None:
    if _LOAD_TASK is not None and not _LOAD_TASK.done():
        await asyncio.shield(_LOAD_TASK)
    if not stt.is_loaded:
        await asyncio.to_thread(stt.load)


async def _idle_unload_loop() -> None:
    while True:
        await asyncio.sleep(30)
        expire_sessions()
        async with _ENGINE:
            if stt.is_loaded and (time.monotonic() - stt.last_used_at) > IDLE_UNLOAD_SECONDS:
                await asyncio.to_thread(stt.unload)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _LOAD_TASK
    _LOAD_TASK = asyncio.create_task(_background_load_stt())
    task = asyncio.create_task(_idle_unload_loop())
    try:
        yield
    finally:
        task.cancel()
        if _LOAD_TASK is not None and not _LOAD_TASK.done():
            _LOAD_TASK.cancel()


app = FastAPI(title="LocalFlow Sidecar", version="0.1.0", lifespan=lifespan)

@app.middleware("http")
async def authenticate(request, call_next):
    supplied = request.headers.get("authorization", "").encode()
    if not secrets.compare_digest(supplied, ("Bearer " + TOKEN).encode()):
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


@app.post("/stream/cancel")
async def cancel(session_id: str = Form(...)):
    _CANCELLED[session_id] = time.monotonic()
    discard_session(session_id)
    return {"ok": True}


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://tauri.localhost", "https://tauri.localhost", "http://localhost:1420"],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


class DictionaryEntryIn(BaseModel):
    spoken_form: str
    written_form: str
    app_profile: str = "all"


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
    pre_paste_text: str = ""
    app_profile: str = "all"


class HistoryCorrectionIn(BaseModel):
    edited_text: str


class GroqKeysIn(BaseModel):
    groq_api_key: str = ""
    groq_api_key_2: str = ""


def _isolate_pasted_span(pasted: str, edited: str, pre_paste: str = "") -> str:
    """Isolate the edited pasted region when textbox already held surrounding text."""
    if not pre_paste:
        return edited
    # Trim matching prefix and suffix shared with pre_paste
    prefix = 0
    limit = min(len(pre_paste), len(edited))
    while prefix < limit and pre_paste[prefix] == edited[prefix]:
        prefix += 1
    suffix = 0
    rem_pre = len(pre_paste) - prefix
    rem_ed = len(edited) - prefix
    while suffix < min(rem_pre, rem_ed) and pre_paste[len(pre_paste) - 1 - suffix] == edited[len(edited) - 1 - suffix]:
        suffix += 1
    span = edited[prefix : len(edited) - suffix if suffix > 0 else len(edited)].strip()
    return span or edited


def extract_word_corrections(
    pasted: str, edited: str, pre_paste: str = ""
) -> list[tuple[str, str]]:
    """Extract 1-3 word manual corrections (including casing/hyphen fixes) from pasted span."""
    target = _isolate_pasted_span(pasted, edited, pre_paste=pre_paste)
    old_words = re.findall(r"[A-Za-z0-9'._-]+", pasted)
    new_words = re.findall(r"[A-Za-z0-9'._-]+", target)
    if not old_words or not new_words:
        return []
    if len(new_words) > max(len(old_words) + 8, int(len(old_words) * 2.2)) and len(old_words) <= 60:
        return []

    sm = difflib.SequenceMatcher(None, [w.lower() for w in old_words], [w.lower() for w in new_words])
    if sm.ratio() < 0.55:
        return []
    learned: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "replace" and 1 <= (i2 - i1) <= 3 and 1 <= (j2 - j1) <= 3:
            spoken = " ".join(old_words[i1:i2])
            written = " ".join(new_words[j1:j2])
            if spoken != written and len(spoken) >= 2:
                learned.append((spoken, written))
        elif tag == "equal":
            # Also catch pure casing fixes (e.g. "fastapi" -> "FastAPI")
            for k in range(i2 - i1):
                sw = old_words[i1 + k]
                ww = new_words[j1 + k]
                if sw != ww and sw.lower() == ww.lower() and any(c.isupper() for c in ww[1:]):
                    learned.append((sw, ww))
    return learned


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
        "stt_loading": bool(_LOAD_TASK is not None and not _LOAD_TASK.done()),
        "stt_provider": stt.provider,
        "groq_configured": bool(formatter.groq_api_key or os.environ.get("GROQ_API_KEY")),
        "ollama_model": formatter.ollama_model,
    }


_CODE_HOTWORDS = [
    "FastAPI", "PostgreSQL", "Kubernetes", "TypeScript", "React", "Tauri", "Rust",
    "Python", "Docker", "GitHub", "Groq API", "Ollama", "CUDA", "pytest", "useEffect", "LocalFlow",
]


def _build_stt_hints(app_profile: AppProfile = "default") -> tuple[str, str | None]:
    """Build profile-scoped (initial_prompt, hotwords) without biasing general chat into tech jargon."""
    dict_terms = [
        d["written_form"]
        for d in storage.list_dictionary()
        if d.get("app_profile", "all") in ("all", app_profile)
    ]
    if app_profile == "code":
        terms = list(dict.fromkeys(dict_terms[:4] + _CODE_HOTWORDS))[:8]
        prompt = "Technical dictation."
        hotwords = ", ".join(terms) if terms else None
        return prompt, hotwords
    prompt = "Natural everyday dictation: LocalFlow."
    hotwords = ", ".join(dict_terms[:8]) if dict_terms else None
    return prompt, hotwords


def _stitch_chunk_texts(parts: list[str]) -> str:
    """Join streaming chunk transcripts while removing 1-2 word overlap duplicates at chunk seams."""
    out_words: list[str] = []
    for part in parts:
        words = part.strip().split()
        if not words:
            continue
        if out_words:
            max_k = min(2, len(out_words), len(words))
            overlap = 0
            for k in range(max_k, 0, -1):
                tail = [w.lower().strip(".,!?") for w in out_words[-k:]]
                head = [w.lower().strip(".,!?") for w in words[:k]]
                if tail == head:
                    overlap = k
                    break
            words = words[overlap:]
        out_words.extend(words)
    return " ".join(out_words).strip()


@app.post("/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    app_name: str = Form("unknown"),
    app_profile: AppProfile = Form("default"),
    raw_mode: bool = Form(False),
    prefer_local: bool = Form(False),
    private_mode: bool = Form(False),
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
        async with _ENGINE:
            await _ensure_stt_loaded()
            prompt_hint, hotwords = _build_stt_hints(app_profile)
            raw_text = await asyncio.to_thread(stt.transcribe, trimmed, initial_prompt=prompt_hint, hotwords=hotwords)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    formatted_text, formatter_used = await formatter.format_text(
        raw_text, app_profile=app_profile, raw_mode=raw_mode, prefer_local=private_mode or prefer_local
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    if formatted_text and not private_mode:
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


def _transcribe_wav_bytes(
    wav_bytes: bytes, prev_context: str = "", app_profile: AppProfile = "default"
) -> tuple[str, int]:
    pcm = decode_wav_to_pcm16k(wav_bytes)
    trimmed = vad.trim(pcm)
    if trimmed.size == 0:
        return "", 0
    audio_ms = int((len(trimmed) / 16000.0) * 1000)
    prompt_hint, hotwords = _build_stt_hints(app_profile)
    if prev_context.strip():
        prompt_hint = f"{prompt_hint} {prev_context.strip()[-250:]}"
    return stt.transcribe(trimmed, initial_prompt=prompt_hint, hotwords=hotwords), audio_ms


@app.post("/stream/start")
async def stream_start():
    await formatter.prewarm()
    return {"ok": True}


@app.post("/stream/chunk")
async def stream_chunk(
    session_id: str = Form(...),
    chunk_index: int = Form(...),
    app_profile: AppProfile = Form("default"),
    audio: UploadFile = File(...),
):
    wav_bytes = await audio.read()
    check_cancelled(session_id)
    _LAST_SEEN[session_id] = time.monotonic()
    sess = _STREAM_SESSIONS.setdefault(session_id, {})
    prev_context = " ".join(sess[k] for k in sorted(sess.keys()) if k < chunk_index and sess[k])
    try:
        async with _ENGINE:
            await _ensure_stt_loaded()
            text, _ = await asyncio.to_thread(
                _transcribe_wav_bytes, wav_bytes, prev_context=prev_context, app_profile=app_profile
            )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    check_cancelled(session_id)
    sess[chunk_index] = text
    return {"ok": True, "text": text}


@app.post("/stream/finish")
async def stream_finish(
    session_id: str = Form(...),
    app_name: str = Form("unknown"),
    app_profile: AppProfile = Form("default"),
    raw_mode: bool = Form(False),
    prefer_local: bool = Form(False),
    private_mode: bool = Form(False),
    expected_chunks: int = Form(..., ge=0),
    total_audio_ms: int = Form(0),
    audio: UploadFile | None = File(None),
):
    t0 = time.perf_counter()
    check_cancelled(session_id)
    chunks = discard_session(session_id)
    if len(chunks) != expected_chunks or any(i not in chunks for i in range(expected_chunks)):
        raise HTTPException(409, "Missing audio chunks; repeat dictation")
    ordered = [chunks[k] for k in sorted(chunks.keys()) if chunks[k]]
    prev_context = " ".join(ordered)
    tail_text = ""
    tail_ms = 0
    if audio is not None:
        wav_bytes = await audio.read()
        if len(wav_bytes) > 44:
            try:
                async with _ENGINE:
                    await _ensure_stt_loaded()
                    tail_text, tail_ms = await asyncio.to_thread(
                        _transcribe_wav_bytes, wav_bytes, prev_context=prev_context, app_profile=app_profile
                    )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    check_cancelled(session_id)
    if tail_text:
        ordered.append(tail_text)
    raw_text = _stitch_chunk_texts(ordered)

    if not raw_text:
        return {"raw_text": "", "formatted_text": "", "latency_ms": 0, "formatter_used": "silence"}

    formatted_text, formatter_used = await formatter.format_text(
        raw_text, app_profile=app_profile, raw_mode=raw_mode, prefer_local=private_mode or prefer_local
    )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    check_cancelled(session_id)
    if formatted_text and not private_mode:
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
    storage.upsert_dictionary(entry.spoken_form, entry.written_form, app_profile=entry.app_profile)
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
    pairs = extract_word_corrections(body.pasted_text, body.edited_text, pre_paste=body.pre_paste_text)
    promoted: list[dict[str, str]] = []
    candidates: list[dict[str, str]] = []
    for spoken, written in pairs:
        if storage.record_candidate(spoken, written, threshold=3, app_profile=body.app_profile):
            promoted.append({"spoken": spoken, "written": written})
        else:
            candidates.append({"spoken": spoken, "written": written})
    return {"learned": promoted, "candidates": candidates}


@app.get("/learning/candidates")
def get_learning_candidates():
    return {"items": storage.list_candidates()}


@app.post("/learning/candidates/{candidate_id}/promote")
def promote_learning_candidate(candidate_id: int):
    if not storage.promote_candidate(candidate_id):
        raise HTTPException(status_code=404, detail="Candidate not found")
    return {"ok": True}


@app.delete("/learning/candidates/{candidate_id}")
def dismiss_learning_candidate(candidate_id: int):
    storage.dismiss_candidate(candidate_id)
    return {"ok": True}


@app.post("/history/{history_id}/correct")
def correct_history_and_learn(history_id: int, body: HistoryCorrectionIn):
    item = storage.get_history_item(history_id)
    if not item:
        raise HTTPException(status_code=404, detail="History item not found")
    pairs = extract_word_corrections(item["formatted_text"], body.edited_text)
    storage.update_history_text(history_id, body.edited_text.strip())
    prof = item.get("app_profile") or "all"
    for spoken, written in pairs:
        storage.upsert_dictionary(spoken, written, app_profile=prof)
    return {"ok": True, "learned": [{"spoken": s, "written": w} for s, w in pairs]}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["LOCALFLOW_PORT"]), access_log=False, log_level="warning")
