import argparse
import io
import json
import logging
from pathlib import Path
import re
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image
from camera import capture
from mqtt_output import publish
from ocr import read_meter, validate_calibration
from gemini import read_cloud, crop_image
from validation import check_progress, consensus

LOG = logging.getLogger("heat-meter")


def save_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class Meter:
    def __init__(self, options, data):
        self.options, self.data = options, data
        self.data.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.status = "대기 중"
        self.last = None
        self.backend = options.get("ocr_backend", "local")
        if self.backend not in ("local", "gemini"):
            raise ValueError("ocr_backend must be local or gemini")
        if not re.fullmatch(r"[a-z0-9_]{1,40}", options["meter_id"]):
            raise ValueError("meter_id must contain only lowercase letters, digits and underscores")
        if options["interval_seconds"] < 60:
            raise ValueError("Minimum interval is 60 seconds")
        if options["enabled"] and options["initial_kwh"] < 0:
            raise ValueError("Set initial_kwh to the current meter reading before enabling")
        self.baseline = {"kwh": options["initial_kwh"], "timestamp": time.time()}

    def calibration(self):
        return json.loads((self.data / "calibration.json").read_text(encoding="utf-8"))

    def crop_config(self):
        path = self.data / "cloud-crop.json"
        if not path.exists():
            raise ValueError("웹 UI에서 LCD 영역을 지정하고 저장하세요.")
        return json.loads(path.read_text(encoding="utf-8"))

    def read(self, image, config=None):
        if self.backend == "gemini":
            return read_cloud(image, config or self.crop_config(), self.options)
        return read_meter(image, config if config is not None else self.calibration())

    def snapshot(self):
        jpeg = capture(self.options["camera_url"], self.options["led_intensity"])
        image = Image.open(io.BytesIO(jpeg))
        image.load()
        temporary = self.data / "latest.tmp"
        temporary.write_bytes(jpeg)
        temporary.replace(self.data / "latest.jpg")
        return image

    def run_cycle(self):
        with self.lock:
            try:
                calibration = self.crop_config() if self.backend == "gemini" else self.calibration()
                readings = []
                for _ in range(3):
                    readings.append(self.read(self.snapshot(), calibration))
                    time.sleep(.3)
                result = consensus(readings)
                now = time.time()
                state_path = self.data / "state.json"
                previous = json.loads(state_path.read_text()) if state_path.exists() else self.baseline
                check_progress(result["kwh"], previous, now, self.options["max_kwh_per_hour"], self.options["max_step_kwh"])
                payload = {key: result[key] for key in ("kwh", "mwh", "upper", "lower")}
                payload["read_at"] = datetime.fromtimestamp(now, timezone.utc).isoformat()
                # Persist the accepted high-water mark before publication. A failed publish
                # can be retried without permitting a smaller reading on the next cycle.
                save_json(state_path, {"kwh": result["kwh"], "timestamp": now})
                publish(self.options, payload)
                self.last, self.status = payload, "정상 기록"
                LOG.info("Recorded %s kWh", payload["kwh"])
                (self.data / "last-good.jpg").write_bytes((self.data / "latest.jpg").read_bytes())
                save_json(self.data / "last-good.json", payload)
            except Exception as error:
                self.status = str(error)
                LOG.warning("Cycle rejected: %s", error)
                try:
                    publish(self.options, status="error")
                except Exception:
                    LOG.warning("Could not publish error status")

    def loop(self):
        while True:
            started = time.monotonic()
            if self.options["enabled"]:
                self.run_cycle()
            time.sleep(max(1, self.options["interval_seconds"] - (time.monotonic() - started)))


def handler_for(meter):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            LOG.debug(fmt, *args)

        def allowed(self):
            # Only HA ingress or local CLI access; no published LAN port in the app.
            return self.client_address[0] in ("127.0.0.1", "::1", "172.30.32.2")

        def send(self, code, body, mime="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.allowed():
                return self.send(403, {"error": "Ingress required"})
            route = self.path.split("?", 1)[0]
            try:
                if route == "/":
                    page = "cloud.html" if meter.backend == "gemini" else "index.html"
                    self.send(200, Path(__file__).with_name(page).read_bytes(), "text/html; charset=utf-8")
                elif route == "/api/status":
                    try:
                        calibration = meter.calibration()
                    except FileNotFoundError:
                        calibration = None
                    self.send(200, {"status": meter.status, "last": meter.last,
                                    "enabled": meter.options["enabled"], "calibration": calibration,
                                    "ocr_backend": meter.backend,
                                    "cloud_crop": meter.crop_config() if (meter.data / "cloud-crop.json").exists() else None})
                elif route == "/latest.jpg":
                    self.send(200, (meter.data / "latest.jpg").read_bytes(), "image/jpeg")
                else:
                    self.send(404, {"error": "Not found"})
            except FileNotFoundError:
                self.send(404, {"error": "먼저 시험 촬영을 실행하세요."})

        def do_POST(self):
            if not self.allowed():
                return self.send(403, {"error": "Ingress required"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= 32768:
                    raise ValueError("Invalid request size")
                self.connection.settimeout(10)
                body = self.rfile.read(length)
            except (ValueError, OSError):
                return self.send(400, {"error": "Invalid request body"})
            if meter.options["enabled"]:
                return self.send(409, {"error": "보정하려면 앱 설정에서 enabled를 끄고 재시작하세요."})
            if not meter.lock.acquire(blocking=False):
                return self.send(409, {"error": "작업 중입니다."})
            try:
                if self.path == "/api/capture":
                    image = meter.snapshot()
                    self.send(200, {"image_size": image.size})
                elif self.path == "/api/calibration":
                    config = json.loads(body)
                    validate_calibration(config)
                    image = Image.open(meter.data / "latest.jpg")
                    result = read_meter(image, config)
                    save_json(meter.data / "calibration.json", config)
                    self.send(200, result)
                elif self.path == "/api/read":
                    self.send(200, meter.read(Image.open(meter.data / "latest.jpg")))
                elif self.path == "/api/crop":
                    config = json.loads(body)
                    crop = crop_image(Image.open(meter.data / "latest.jpg"), config)
                    save_json(meter.data / "cloud-crop.json", config)
                    self.send(200, {"saved": True, "crop_size": crop.size,
                                    "message": "LCD 영역 저장 완료. 아직 API를 호출하지 않았습니다."})
                else:
                    self.send(404, {"error": "Not found"})
            except Exception as error:
                self.send(400, {"error": str(error)})
            finally:
                meter.lock.release()
    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--options", type=Path, default=Path("/data/options.json"))
    parser.add_argument("--data", type=Path, default=Path("/data"))
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8099)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    meter = Meter(json.loads(args.options.read_text(encoding="utf-8")), args.data)
    threading.Thread(target=meter.loop, daemon=True).start()
    ThreadingHTTPServer((args.bind, args.port), handler_for(meter)).serve_forever()
