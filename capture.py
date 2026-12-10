"""Capture one illuminated JPEG using the stock Arduino CameraWebServer."""
import argparse
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener


def capture(base_url, intensity, output):
    # LAN camera traffic must not go through a corporate HTTP proxy.
    client = build_opener(ProxyHandler({}))
    base_url = base_url.rstrip("/")

    def get(path):
        with client.open(base_url + path, timeout=20) as response:
            return response.read()

    def led(value):
        get("/control?" + urlencode({"var": "led_intensity", "val": value}))

    status = json.loads(get("/status"))
    if "led_intensity" not in status:
        raise RuntimeError("Firmware does not expose led_intensity")
    previous = int(status["led_intensity"])
    try:
        led(intensity)
        # Discard the first frame to reduce the chance of a stale buffered image.
        get("/capture")
        jpeg = get("/capture")
        if not (jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")):
            raise RuntimeError("Camera did not return a complete JPEG")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(jpeg)
    finally:
        led(previous)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://192.168.0.7")
    parser.add_argument("--led", type=int, default=32, choices=range(256), metavar="0..255")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or Path(__file__).parent / "captures" / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".jpg")
    print(capture(args.url, args.led, destination).resolve())
