"""Run inside the built image; no host ports or MQTT credentials required."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.request import urlopen, Request
from PIL import Image

with tempfile.TemporaryDirectory() as folder:
    options = Path(folder) / "options.json"
    config = json.loads(Path("/fixtures/options.company.json").read_text())
    config["ocr_backend"] = os.environ.get("OCR_BACKEND", "local")
    config["gemini_api_key"] = "SMOKE_SECRET_DO_NOT_EXPOSE"
    options.write_text(json.dumps(config))
    process = subprocess.Popen(["python", "/app/app.py", "--options", str(options),
                                "--data", folder, "--bind", "127.0.0.1"])
    try:
        for attempt in range(40):
            if process.poll() is not None:
                raise RuntimeError("Container app exited during startup")
            try:
                with urlopen("http://127.0.0.1:8099/api/status", timeout=1) as response:
                    status = json.load(response)
                assert status["enabled"] is False
                assert "SMOKE_SECRET" not in json.dumps(status)
                assert status["ocr_backend"] == config["ocr_backend"]
                with urlopen("http://127.0.0.1:8099/", timeout=1) as response:
                    assert ("Gemini 시험 판독" if config["ocr_backend"] == "gemini" else "난방 계량기 보정") in response.read().decode()
                if config["ocr_backend"] == "gemini":
                    Image.new("RGB", (800,600), "white").save(Path(folder)/"latest.jpg")
                    crop = {"image_size": [800,600], "rect": [.35,.35,.8,.7]}
                    request = Request("http://127.0.0.1:8099/api/crop", data=json.dumps(crop).encode(), headers={"Content-Type":"application/json"})
                    with urlopen(request, timeout=2) as response:
                        assert json.load(response)["crop_size"] == [360,210]
                    with urlopen("http://127.0.0.1:8099/api/status", timeout=1) as response:
                        assert json.load(response)["cloud_crop"] == crop
                print("Linux container startup, web UI and status API passed")
                break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError("Web service did not start")
    finally:
        process.terminate()
        process.wait(timeout=10)
