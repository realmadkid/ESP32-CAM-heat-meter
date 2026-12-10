import base64
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "heat_meter"))
sys.path.insert(0, str(ROOT / ".deps"))
from gemini import read_cloud, crop_image, parse_result
from app import Meter


def response(upper="00000", lower="458", readable=True):
    return {"status": "completed", "steps": [{"type": "model_output", "content": [
        {"type": "text", "text": json.dumps({"readable": readable, "upper": upper, "lower": lower})}]}]}


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (800, 600), "white")
        self.crop = {"image_size": [800, 600], "rect": [.35, .35, .8, .7]}
        self.options = {"gemini_api_key": "TEST_ONLY_SECRET"}

    def test_value_and_rollover(self):
        self.assertEqual(parse_result(response())["kwh"], 458)
        self.assertEqual(parse_result(response("00001", "000"))["kwh"], 1000)
        self.assertEqual(parse_result(response())["mwh"], "0.458")

    def test_ambiguous_malformed_and_incomplete_rejected(self):
        for item in [response(readable=False), response(lower="45B"), response(upper="0"),
                     response(lower=458), {**response(), "status": "incomplete"},
                     {"status": "completed", "steps": []}]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse_result(item)

    def test_crop_geometry_and_resolution(self):
        self.assertEqual(crop_image(self.image, self.crop).size, (360, 210))
        for rect in ([.8,.7,.35,.35], [0,0,1,float("nan")], [0,0,.01,.01], [-1,0,1,1]):
            with self.assertRaises(ValueError):
                crop_image(self.image, {**self.crop, "rect": rect})
        with self.assertRaises(ValueError):
            crop_image(Image.new("RGB", (640,480)), self.crop)

    def test_request_sends_only_crop_and_no_key_in_url(self):
        with patch("gemini.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(json.dumps(response()).encode())
            self.assertEqual(read_cloud(self.image, self.crop, self.options)["kwh"],458)
            request = opener.return_value.open.call_args.args[0]
            self.assertNotIn(self.options["gemini_api_key"], request.full_url)
            payload = json.loads(request.data)
            self.assertFalse(payload["store"])
            jpeg = base64.b64decode(payload["input"][1]["data"])
            self.assertEqual(Image.open(io.BytesIO(jpeg)).size,(360,210))
            opener.return_value.open.assert_called_once()

    def test_errors_never_echo_secret_and_do_not_retry(self):
        with patch("gemini.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("url",403,self.options["gemini_api_key"],{},None)
            with self.assertRaises(ValueError) as caught:
                read_cloud(self.image,self.crop,self.options)
            self.assertNotIn(self.options["gemini_api_key"], str(caught.exception))
            opener.return_value.open.assert_called_once()
        with patch("gemini.build_opener") as opener, self.assertRaises(ValueError):
            read_cloud(self.image,self.crop,{})
        opener.assert_not_called()

    def test_cloud_cycle_consensus_and_persistence(self):
        options=json.loads((ROOT/'examples/options.company.json').read_text())
        options.update(ocr_backend="gemini",initial_kwh=458)
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory);meter=Meter(options,data)
            (data/'cloud-crop.json').write_text(json.dumps(self.crop))
            (data/'latest.jpg').write_bytes(b'fixture')
            with patch.object(meter,'snapshot',return_value=self.image), patch('app.read_cloud',return_value=parse_result(response())) as reader, patch('app.publish') as publish, patch('app.time.sleep'):
                meter.run_cycle()
                self.assertEqual(reader.call_count,3)
                self.assertEqual(publish.call_args.args[1]['kwh'],458)
            self.assertEqual(json.loads((data/'state.json').read_text())['kwh'],458)
            with patch.object(meter,'snapshot',return_value=self.image), patch('app.read_cloud',side_effect=[parse_result(response()),parse_result(response(lower='459')),parse_result(response())]), patch('app.publish') as publish, patch('app.time.sleep'):
                meter.run_cycle()
                publish.assert_called_once_with(options,status='error')
            self.assertEqual(json.loads((data/'state.json').read_text())['kwh'],458)


if __name__ == '__main__':
    unittest.main()
