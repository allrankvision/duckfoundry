"""Fetch only the six pinned official policies needed by the integration lab."""

import hashlib
import json
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REV = "236d1835b03ac7b45d962efbf2fe3a6940206112"
repo = "pollen-robotics/microduck-policies"
directory = ROOT / ".tools/policies"
directory.mkdir(parents=True, exist_ok=True)
url = f"https://huggingface.co/api/models/{repo}/tree/{REV}"
with urllib.request.urlopen(url, timeout=30) as response:
    listing = {item["path"]: item for item in json.load(response)}
for skill in (
    "velstand",
    "alpha_sitstand",
    "ball_kick_left",
    "ball_kick_right",
    "alpha_ground_pick",
    "roulade",
):
    filename = skill + ".onnx"
    path = directory / filename
    expected = listing[filename]["lfs"]["oid"]
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
        continue
    with urllib.request.urlopen(
        f"https://huggingface.co/{repo}/resolve/{REV}/{filename}", timeout=60
    ) as response:
        content = response.read()
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"模型哈希不匹配 {filename}")
    temporary = directory / (uuid.uuid4().hex + ".part")
    temporary.write_bytes(content)
    temporary.replace(path)
