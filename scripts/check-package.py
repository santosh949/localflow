"""Test an unpacked Windows release in an isolated, offline app profile."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

root = Path(sys.argv[1]).resolve()
python = root / "runtime" / "python.exe"
server = root / "_up_" / "sidecar" / "server.py"
assert python.is_file() and server.is_file() and (root / "localflow.exe").is_file()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with tempfile.TemporaryDirectory() as tmp:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = secrets.token_hex(32)
    env = dict(os.environ, LOCALFLOW_PORT=str(port), LOCALFLOW_TOKEN=token,
               APPDATA=tmp, LOCALAPPDATA=tmp, PYTHONNOUSERSITE="1",
               HF_HUB_OFFLINE="1", GROQ_API_KEY="", GROQ_API_KEY_2="",
               PATH=os.environ["SystemRoot"] + r"\System32")
    for key in ("PYTHONHOME", "PYTHONPATH"):
        env.pop(key, None)
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen([str(python), "-B", str(server)], cwd=server.parent, env=env)
    try:
        for _ in range(180):
            if proc.poll() is not None:
                raise RuntimeError("Service exited before startup")
            try:
                opener.open(base + "/history", timeout=2)
                raise AssertionError("History accepted anonymous access")
            except urllib.error.HTTPError as error:
                assert error.code == 401
                break
            except OSError:
                time.sleep(0.5)
        for path in ("/health", "/history", "/dictionary", "/config", "/analytics"):
            req = urllib.request.Request(base + path, headers={"Authorization": "Bearer " + token})
            with opener.open(req, timeout=10) as response:
                assert response.status == 200 and isinstance(json.load(response), dict)
        print("Offline startup, authorization and five dashboard endpoints passed")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
