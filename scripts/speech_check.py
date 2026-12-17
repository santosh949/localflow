"""Run deterministic synthetic dictation through the local authenticated API."""
import json
import os
from pathlib import Path
import re
import sys
import time

model, device, folder = sys.argv[1:]
os.environ.update(APPDATA=folder, LOCALAPPDATA=folder, HF_HUB_OFFLINE="1",
                  GROQ_API_KEY="", GROQ_API_KEY_2="")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sidecar"))
import server
from fastapi.testclient import TestClient
from faster_whisper import WhisperModel
from stt import _register_nvidia_dlls

_register_nvidia_dlls()
server.stt._model = WhisperModel(model, device=device, cpu_threads=3, local_files_only=True,
                                compute_type="int8_float16" if device == "cuda" else "int8")
client = TestClient(server.app, headers={"Authorization": "Bearer " + server.TOKEN})
errors = []
for case in json.loads(Path("scripts/speech-cases.json").read_text()):
    profile = case["profile"]
    start = time.perf_counter()
    audio = (Path(folder) / (profile + ".wav")).read_bytes()
    chunk = client.post("/stream/chunk", data={"session_id": profile, "app_profile": profile,
                        "chunk_index": 0}, files={"audio": ("sample.wav", audio, "audio/wav")})
    chunk.raise_for_status()
    result = client.post("/stream/finish", data={"session_id": profile, "expected_chunks": 1,
                         "private_mode": True, "raw_mode": True})
    result.raise_for_status()
    text = result.json()["formatted_text"]
    print(device, profile, round(time.perf_counter() - start, 2), text, flush=True)
    if re.findall(r"\w+", text.lower()) != re.findall(r"\w+", case["text"].lower()):
        errors.append(profile)
assert not server.storage.list_history()
if errors:
    raise SystemExit("Word mismatch in: " + ", ".join(errors))
