import json
import os
import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
import server
from formatter import TextFormatter
from storage import LocalFlowStorage

client = TestClient(server.app, headers={"Authorization": "Bearer " + server.TOKEN})


@pytest.mark.parametrize("path", ["/history", "/config", "/dictionary", "/health"])
def test_session_required(path):
    assert TestClient(server.app).get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(path).status_code == 200


def test_origin_policy():
    headers = {"Origin": "https://example.invalid", "Access-Control-Request-Method": "GET",
               "Access-Control-Request-Headers": "authorization"}
    assert client.options("/history", headers=headers).status_code == 400
    headers["Origin"] = "http://tauri.localhost"
    assert client.options("/history", headers=headers).status_code == 200


def test_missing_chunks_never_format():
    with patch.object(server.formatter, "format_text", new=AsyncMock()) as fmt:
        result = client.post("/stream/finish", data={"session_id": "lost", "expected_chunks": 1})
        assert result.status_code == 409
        fmt.assert_not_awaited()


def test_cancel_and_expire():
    for sid in ("old", "cancel", "keep"):
        server._STREAM_SESSIONS[sid] = {0: "sample"}
        server._LAST_SEEN[sid] = time.monotonic()
    server._LAST_SEEN["old"] -= 610
    server.expire_sessions()
    assert client.post("/stream/cancel", data={"session_id": "cancel"}).is_success
    assert "old" not in server._STREAM_SESSIONS and "cancel" not in server._STREAM_SESSIONS
    assert server.discard_session("keep") == {0: "sample"}


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_key_migration(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"groq_api_key": "sample-first", "other": 5}))
    store = LocalFlowStorage(tmp_path / "test.db")
    first = TextFormatter(store)
    assert first.groq_api_key == "sample-first"
    assert "sample-first" not in cfg.read_text()
    first.save_keys("", "sample-second")
    assert "sample-second" not in cfg.read_text()
    assert json.loads(cfg.read_text())["other"] == 5
    restored = TextFormatter(store)
    assert restored.groq_api_key_2 == "sample-second"
    assert restored.groq_api_key == "sample-first"


def test_private_mode_prevents_cloud_and_history():
    sid = "private"
    server._STREAM_SESSIONS[sid] = {0: "Private meeting"}
    with patch.object(server.formatter, "groq_api_key", "sample-key"), \
         patch.object(server.formatter, "_call_groq", new=AsyncMock()) as cloud, \
         patch("formatter._ollama_ready", return_value=False), \
         patch.object(server.storage, "add_history") as history:
        result = client.post("/stream/finish", data={
            "session_id": sid, "expected_chunks": 1, "private_mode": True})
        assert result.json()["formatted_text"] == "Private meeting"
        cloud.assert_not_awaited()
        history.assert_not_called()


@pytest.mark.parametrize("index", [-1, 1, 99])
def test_invalid_sequence_never_pastes(index):
    server._STREAM_SESSIONS["bad"] = {index: "incomplete"}
    reply = client.post("/stream/finish", data={"session_id": "bad", "expected_chunks": 1})
    assert reply.status_code == 409
    assert "bad" not in server._STREAM_SESSIONS


def test_replayed_chunk_and_silent_chunk():
    data = {"session_id": "retry", "chunk_index": 0, "app_profile": "code"}
    with patch("server._ensure_stt_loaded", new=AsyncMock()), \
         patch("server._transcribe_wav_bytes", side_effect=[("hello", 1), ("hello", 1), ("", 0)]) as stt:
        for index in [0, 0, 1]:
            result = client.post("/stream/chunk", data={**data, "chunk_index": index},
                                 files={"audio": ("c.wav", b"test", "audio/wav")})
            assert result.status_code == 200
        assert stt.call_args.kwargs["app_profile"] == "code"
        assert stt.call_args.kwargs["prev_context"] == "hello"
    result = client.post("/stream/finish", data={"session_id": "retry", "expected_chunks": 2,
                         "raw_mode": True, "private_mode": True})
    assert result.json()["raw_text"] == "hello"


def test_delayed_cuda_error_falls_back_to_cpu(tmp_path):
    from stt import ParakeetSttEngine
    from unittest.mock import MagicMock
    gpu = MagicMock()
    gpu.transcribe.side_effect = RuntimeError("CUDA libraries unavailable")
    cpu = MagicMock()
    with patch("ctranslate2.get_cuda_device_count", return_value=1), \
         patch("ctypes.WinDLL", create=True), \
         patch("faster_whisper.WhisperModel", side_effect=[gpu, cpu]), \
         patch("stt.default_models_dir", return_value=tmp_path):
        engine = ParakeetSttEngine()
        engine.load()
        gpu.transcribe.assert_called_once()
        assert engine._model is cpu
        assert ":cpu:" in engine.provider


@pytest.mark.parametrize("method,path", [("POST", "/config"), ("POST", "/stream/finish"),
                                        ("DELETE", "/dictionary/1"), ("POST", "/learn")])
def test_writes_require_authentication(method, path):
    assert TestClient(server.app).request(method, path).status_code == 401


def test_cancel_while_formatting_skips_history():
    import asyncio
    import httpx

    async def exercise():
        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_format(*args, **kwargs):
            started.set()
            await release.wait()
            return "Do not save", "test"

        sid = "in-flight"
        server._STREAM_SESSIONS[sid] = {0: "Do not save"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                                    base_url="http://localhost",
                                    headers={"Authorization": "Bearer " + server.TOKEN}) as api:
            with patch.object(server.formatter, "format_text", new=slow_format), \
                 patch.object(server.storage, "add_history") as history:
                pending = asyncio.create_task(api.post("/stream/finish", data={
                    "session_id": sid, "expected_chunks": 1}))
                await asyncio.wait_for(started.wait(), 3)
                assert (await api.post("/stream/cancel", data={"session_id": sid})).is_success
                release.set()
                assert (await pending).status_code == 409
                history.assert_not_called()
                server._CANCELLED[sid] -= 610
                server.expire_sessions()
                assert sid not in server._CANCELLED

    asyncio.run(exercise())
