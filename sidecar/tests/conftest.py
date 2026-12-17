"""Isolate module-level storage before the app is imported."""
import os
import tempfile

_sandbox = tempfile.TemporaryDirectory()
os.environ.update(APPDATA=_sandbox.name, LOCALAPPDATA=_sandbox.name, GROQ_API_KEY="",
                  GROQ_API_KEY_2="", HF_HUB_OFFLINE="1", LOCALFLOW_TOKEN="test-only")
