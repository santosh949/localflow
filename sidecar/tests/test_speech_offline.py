"""Optional real-model regression. Point both variables at local test fixtures."""
import os
from pathlib import Path

import pytest
import server
from fastapi.testclient import TestClient


@pytest.mark.skipif(not (os.getenv("LF_TEST_MODEL") and os.getenv("LF_TEST_WAV")),
                    reason="requires cached Whisper and a 16 kHz mono PCM WAV")
def test_code_profile_sentence(monkeypatch):
    from faster_whisper import WhisperModel

    model = WhisperModel(os.environ["LF_TEST_MODEL"], device="cpu", compute_type="int8",
                         cpu_threads=3, local_files_only=True)
    monkeypatch.setattr(server.stt, "_model", model)
    client = TestClient(server.app, headers={"Authorization": "Bearer " + server.TOKEN})
    response = client.post("/stream/chunk", data={"session_id": "voice", "chunk_index": 0,
                           "app_profile": "code"},
                           files={"audio": ("sample.wav", Path(os.environ["LF_TEST_WAV"]).read_bytes(), "audio/wav")})
    assert response.is_success
    final = client.post("/stream/finish", data={"session_id": "voice", "expected_chunks": 1,
                                               "raw_mode": "true"})
    assert final.is_success
    expected = "please send the project report before friday morning"
    assert final.json()["formatted_text"].lower().strip(". ") == expected
