"""Stock CameraWebServer capture with short illumination and restoration."""
import json
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener


def capture(url, intensity=32):
    parsed = urlsplit(url)
    if parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.query or parsed.fragment:
        raise ValueError("camera_url must be an http:// camera address")
    if not 0 <= intensity <= 255:
        raise ValueError("Invalid LED intensity")
    client = build_opener(ProxyHandler({}))

    def get(path):
        with client.open(url.rstrip("/") + path, timeout=20) as response:
            data = response.read(8 * 1024 * 1024 + 1)
            if len(data) > 8 * 1024 * 1024:
                raise ValueError("Camera response too large")
            return data

    def led(value):
        get("/control?" + urlencode({"var": "led_intensity", "val": value}))

    status = json.loads(get("/status"))
    previous = int(status["led_intensity"])
    try:
        led(intensity)
        get("/capture")  # discard buffered frame
        jpeg = get("/capture")
        if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            raise ValueError("Incomplete camera JPEG")
        return jpeg
    finally:
        led(previous)
