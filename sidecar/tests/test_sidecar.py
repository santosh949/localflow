"""Unit & integration tests for LocalFlow Python sidecar."""

import asyncio
import io
import wave
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
from fastapi.testclient import TestClient

from formatter import TextFormatter
from prompts import build_system_prompt
import server
from server import _build_stt_hints, _stitch_chunk_texts, app, decode_wav_to_pcm16k, extract_word_corrections
from storage import LocalFlowStorage
from vad import SileroVadTrimmer


def make_wav_bytes(samples: np.ndarray, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    pcm16 = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def test_storage_dictionary_snippets_and_history(tmp_path: Path):
    store = LocalFlowStorage(db_path=tmp_path / "test.db")
    store.upsert_dictionary("post gres", "PostgreSQL")
    store.upsert_snippet("my email", "santhosh@example.com")

    assert store.apply_deterministic_rules("use post gres here") == "use PostgreSQL here"
    assert store.apply_deterministic_rules("My Email.") == "santhosh@example.com"

    row_id = store.add_history(
        app_name="Code.exe",
        app_profile="code",
        raw_text="um check post gres",
        formatted_text="Check PostgreSQL.",
        latency_ms=180,
        formatter_used="groq:llama-3.1-8b-instant",
    )
    assert row_id > 0
    items = store.list_history(limit=10, query="PostgreSQL")
    assert len(items) == 1
    assert items[0]["app_profile"] == "code"


def test_vad_trims_silence_and_keeps_speech():
    trimmer = SileroVadTrimmer(model_path=None, sample_rate=16000)
    silence = np.zeros(16000, dtype=np.float32)
    assert trimmer.trim(silence).size == 0

    t = np.linspace(0, 0.4, int(16000 * 0.4), endpoint=False, dtype=np.float32)
    tone = 0.25 * np.sin(2 * np.pi * 440 * t)
    padded = np.concatenate([np.zeros(8000, dtype=np.float32), tone, np.zeros(8000, dtype=np.float32)])
    trimmed = trimmer.trim(padded)
    assert 0 < trimmed.size < padded.size


def test_prompts_contain_tone_question_and_list_rules():
    code_prompt = build_system_prompt("code", vocab_hints=["FastAPI", "FastAPI", "kubectl"])
    assert "code editor or terminal" in code_prompt.lower()
    assert "question" in code_prompt.lower()
    assert "numbered list" in code_prompt.lower()
    assert "FastAPI, kubectl" in code_prompt


def test_formatter_groq_and_ollama_fallback(tmp_path: Path):
    store = LocalFlowStorage(db_path=tmp_path / "fmt.db")
    fmt = TextFormatter(storage=store, groq_api_key="test-key")

    with patch.object(fmt, "_call_groq", new=AsyncMock(return_value="1. Milk\n2. Eggs")):
        out, used = asyncio.run(fmt.format_text("first milk second eggs", app_profile="default"))
        assert out == "1. Milk\n2. Eggs"
        assert used.startswith("groq:")

    # Groq fails -> falls back to Ollama
    with (
        patch.object(fmt, "_call_groq", new=AsyncMock(side_effect=RuntimeError("timeout"))),
        patch("formatter._ollama_ready", return_value=True),
        patch.object(fmt, "_call_ollama", new=AsyncMock(return_value="Is the server up?")),
    ):
        out, used = asyncio.run(fmt.format_text("is the server up", app_profile="chat"))
        assert out == "Is the server up?"
        assert used.startswith("ollama:")

    # Guard rejects LLM if it silently drops >50% of substantive words without a correction cue
    with patch.object(fmt, "_call_groq", new=AsyncMock(return_value="I don't like you.")):
        out, _ = asyncio.run(
            fmt.format_text(
                "I really like you and also I want to say I don't like you",
                app_profile="default",
            )
        )
        assert "really like you" in out and "don't like you" in out

    # Guard allows compacting hesitation fillers + spelled-out acronyms ("fast a p i" -> "FastAPI")
    with patch.object(fmt, "_call_groq", new=AsyncMock(return_value="Check if FastAPI and kubectl work.")):
        out, used = asyncio.run(
            fmt.format_text("um check if fast a p i and cube ctl work", app_profile="code")
        )
        assert out == "Check if FastAPI and kubectl work."
        assert used.startswith("groq:")


def test_decode_wav_and_health_endpoint():
    t = np.linspace(0, 0.1, 1600, endpoint=False, dtype=np.float32)
    wav_bytes = make_wav_bytes(0.1 * np.sin(2 * np.pi * 220 * t))
    pcm = decode_wav_to_pcm16k(wav_bytes)
    assert pcm.shape == (1600,)

    client = TestClient(app, headers={"Authorization": f"Bearer {server.TOKEN}"})
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_extract_word_corrections():
    pairs = extract_word_corrections(
        "please check if the crop appear is online",
        "please check if the Groq API is online",
    )
    assert pairs == [("crop appear", "Groq API")]


def test_profile_scoped_dictionary_and_stitching(tmp_path: Path):
    store = LocalFlowStorage(db_path=tmp_path / "scoped.db")
    store.upsert_dictionary("trust", "Rust", app_profile="code")
    assert store.apply_deterministic_rules("I trust you", app_profile="chat") == "I trust you"
    assert store.apply_deterministic_rules("use trust here", app_profile="code") == "use Rust here"

    assert _stitch_chunk_texts(["deploy the", "the server now"]) == "deploy the server now"
    code_prompt, code_hw = _build_stt_hints("code")
    chat_prompt, chat_hw = _build_stt_hints("chat")
    assert code_hw and "FastAPI" in code_hw
    assert "FastAPI" not in (chat_hw or "")
    assert "Technical" in code_prompt and "Natural" in chat_prompt


def test_span_isolated_three_edit_learning(tmp_path: Path):
    store = LocalFlowStorage(db_path=tmp_path / "learn.db")
    # Existing email body before paste should not break extraction
    pairs = extract_word_corrections(
        "deploy with cube ctl now",
        "Hi team,\n\ndeploy with kubectl now\n\nThanks",
        pre_paste="Hi team,\n\n\n\nThanks",
    )
    assert pairs == [("cube ctl", "kubectl")]

    # Casing fix detection
    case_pairs = extract_word_corrections("use fastapi here", "use FastAPI here")
    assert case_pairs == [("fastapi", "FastAPI")]

    # Threshold = 3 promotion
    assert store.record_candidate("cube ctl", "kubectl", threshold=3, app_profile="code") is False
    assert store.record_candidate("cube ctl", "kubectl", threshold=3, app_profile="code") is False
    assert store.record_candidate("cube ctl", "kubectl", threshold=3, app_profile="code") is True
    assert any(d["written_form"] == "kubectl" for d in store.list_dictionary())


def test_stt_warmup_skips_errors_safely():
    from stt import ParakeetSttEngine

    eng = ParakeetSttEngine()
    class DummyModel:
        def transcribe(self, *args, **kwargs):
            return [], None

    eng._model = DummyModel()
    eng.warmup()


def test_stream_chunk_and_finish_stitching():
    t = np.linspace(0, 0.2, 3200, endpoint=False, dtype=np.float32)
    wav_bytes = make_wav_bytes(np.zeros_like(t))
    client = TestClient(app, headers={"Authorization": f"Bearer {server.TOKEN}"})
    with (
        patch("server._ensure_stt_loaded", new=AsyncMock()),
        patch("server._transcribe_wav_bytes", side_effect=[("First part", 2000), ("second part.", 1000)]),
        patch("server.formatter.format_text", new=AsyncMock(return_value=("First part second part.", "fast_clean"))),
    ):
        r1 = client.post(
            "/stream/chunk",
            data={"session_id": "s-test", "chunk_index": 0},
            files={"audio": ("c0.wav", wav_bytes, "audio/wav")},
        )
        assert r1.status_code == 200
        r2 = client.post(
            "/stream/finish",
            data={"session_id": "s-test", "app_name": "Code.exe", "app_profile": "code", "total_audio_ms": 3000, "expected_chunks": 1},
            files={"audio": ("tail.wav", wav_bytes, "audio/wav")},
        )
        assert r2.status_code == 200
        assert r2.json()["raw_text"] == "First part second part."
