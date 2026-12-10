import io
import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "heat_meter"))
sys.path.insert(0, str(ROOT / ".deps"))
from ocr import read_meter, decode_digit, validate_calibration
from validation import check_progress, consensus
from mqtt_output import messages, publish
from camera import capture
from app import Meter, handler_for
from http.server import ThreadingHTTPServer
from urllib.request import ProxyHandler, build_opener, Request


class ReadingTests(unittest.TestCase):
    def test_reference_photo(self):
        photo = Path(os.environ.get("REFERENCE_IMAGE", str(ROOT / "captures" / "reference-photo.jpg")))
        if not photo.exists():
            self.skipTest("Private reference photo is not distributed")
        config = json.loads((ROOT / "examples/reference-calibration.json").read_text())
        image = Image.open(photo)
        for brightness in (.8, 1, 1.2):
            result = read_meter(ImageEnhance.Brightness(image).enhance(brightness), config)
            self.assertEqual((result["upper"], result["lower"], result["kwh"]), ("00000", "301", 301))

    def test_all_digits_with_lighting_gradient(self):
        segments = {"0":"abcdef", "1":"bc", "2":"abdeg", "3":"abcdg", "4":"bcfg",
                    "5":"acdfg", "6":"acdefg", "7":"abc", "8":"abcdefg", "9":"abcdfg"}
        rects = {"a":(13,3,66,15), "b":(64,19,77,59), "c":(64,80,77,120),
                 "d":(13,124,66,136), "e":(3,80,16,120), "f":(3,19,16,59), "g":(13,63,66,76)}
        for expected, active in segments.items():
            tile = Image.new("L", (80,140), 180)
            draw = ImageDraw.Draw(tile)
            for segment in active:
                draw.rectangle(rects[segment], fill=60)
            arr = np.array(tile, dtype=float) - np.arange(140)[:,None] * .3
            self.assertEqual(decode_digit(Image.fromarray(arr.astype("uint8")))[0], expected)

    def test_blank_and_resolution_change_rejected(self):
        with self.assertRaises(ValueError):
            decode_digit(Image.new("RGB", (80,140), "gray"))
        config = json.loads((ROOT / "examples/reference-calibration.json").read_text())
        with self.assertRaisesRegex(ValueError, "resolution"):
            read_meter(Image.new("RGB", (320,240)), config)

    def test_invalid_calibration_rejected(self):
        config = json.loads((ROOT / "examples/reference-calibration.json").read_text())
        config["digits"][0].reverse()
        with self.assertRaises(ValueError):
            validate_calibration(config)

    def test_rollover_and_outliers(self):
        previous = {"kwh":999, "timestamp":1000}
        check_progress(1000, previous, 4600, 30, 100)
        for value in (0, 998, 1100):
            with self.assertRaises(ValueError):
                check_progress(value, previous, 4600, 30, 100)
        with self.assertRaises(ValueError):
            check_progress(999, previous, 900, 30, 100)
        with self.assertRaises(ValueError):
            check_progress(1200, previous, 1000000, 30, 100)

    def test_unanimous_readings_required(self):
        self.assertEqual(consensus([{"kwh":301}]*3)["kwh"],301)
        for values in ([301,301,302],[301,301],[]):
            with self.assertRaises(ValueError):
                consensus([{"kwh":n} for n in values])


class CameraTests(unittest.TestCase):
    def test_led_restored_when_capture_fails(self):
        calls = []
        class Client:
            def open(self, url, timeout):
                calls.append(url)
                if url.endswith('/status'):
                    return io.BytesIO(b'{"led_intensity":0}')
                if '/capture' in url:
                    raise TimeoutError("camera timeout")
                return io.BytesIO(b'')
        with patch('camera.build_opener', return_value=Client()):
            with self.assertRaises(TimeoutError):
                capture('http://camera',32)
        self.assertTrue(calls[-1].endswith('var=led_intensity&val=0'))


class IntegrationTests(unittest.TestCase):
    def options(self):
        return json.loads((ROOT / 'examples/options.company.json').read_text())

    def test_real_mqtt_client_against_local_protocol_stub(self):
        # Exercises real paho CONNECT, QoS1 PUBLISH/PUBACK and disconnect.
        server = socket.socket()
        server.bind(('127.0.0.1',0)); server.listen(1); server.settimeout(10)
        received, errors = [], []
        def broker():
            try:
                conn,_=server.accept()
                with conn:
                    conn.settimeout(10)
                    def read(n):
                        data=b''
                        while len(data)<n:
                            part=conn.recv(n-len(data))
                            if not part: raise EOFError()
                            data+=part
                        return data
                    while True:
                        kind=read(1)[0]; size=0; multiplier=1
                        while True:
                            b=read(1)[0];size+=(b&127)*multiplier;multiplier*=128
                            if b<128: break
                        body=read(size)
                        if kind>>4==1: conn.sendall(b'\x20\x02\x00\x00')
                        elif kind>>4==3:
                            n=struct.unpack('!H',body[:2])[0]
                            received.append((body[2:2+n].decode(),body[4+n:].decode(),bool(kind&1)))
                            conn.sendall(b'\x40\x02'+body[2+n:4+n])
                        elif kind>>4==14: break
            except Exception as e: errors.append(e)
            finally: server.close()
        thread=threading.Thread(target=broker);thread.start()
        options=self.options();options['mqtt_host']='127.0.0.1';options['mqtt_port']=server.getsockname()[1]
        publish(options, {'kwh':301,'read_at':'2026-12-02T00:00:00+00:00'})
        thread.join(12)
        self.assertFalse(errors);self.assertFalse(thread.is_alive())
        self.assertEqual(len(received),5)
        state=[m for m in received if m[0].endswith('/reading')][0]
        self.assertEqual(json.loads(state[1])['kwh'],301);self.assertFalse(state[2])
        discovery=json.loads(received[0][1])
        self.assertEqual(discovery['state_class'],'total_increasing')
        self.assertEqual(discovery['unit_of_measurement'],'kWh')

    def test_failed_ocr_never_publishes_numeric_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            meter=Meter(self.options(),Path(directory))
            with patch.object(meter,'calibration',side_effect=ValueError('bad calibration')),patch('app.publish') as send:
                meter.run_cycle()
                send.assert_called_once_with(meter.options,status='error')
                self.assertFalse((Path(directory)/'state.json').exists())

    def test_successful_cycle_and_restart_preserve_high_water_mark(self):
        with tempfile.TemporaryDirectory() as directory:
            options=self.options();options['initial_kwh']=301
            data=Path(directory);meter=Meter(options,data)
            (data/'latest.jpg').write_bytes(b'test-image')
            result={'upper':'00000','lower':'301','kwh':301,'mwh':'0.301'}
            with patch.object(meter,'calibration',return_value={}),patch.object(meter,'snapshot'),patch('app.read_meter',return_value=result),patch('app.time.sleep'),patch('app.publish') as send:
                meter.run_cycle()
                self.assertEqual(send.call_args.args[1]['kwh'],301)
            self.assertEqual(json.loads((data/'state.json').read_text())['kwh'],301)
            self.assertEqual(json.loads((data/'last-good.json').read_text())['lower'],'301')
            restarted=Meter(options,data)
            smaller={**result,'lower':'300','kwh':300,'mwh':'0.300'}
            with patch.object(restarted,'calibration',return_value={}),patch.object(restarted,'snapshot'),patch('app.read_meter',return_value=smaller),patch('app.time.sleep'),patch('app.publish') as send:
                restarted.run_cycle()
                send.assert_called_once_with(options,status='error')
            self.assertEqual(json.loads((data/'state.json').read_text())['kwh'],301)

    def test_web_endpoints_and_running_calibration_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            meter=Meter(self.options(),Path(directory))
            server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(meter))
            thread=threading.Thread(target=server.serve_forever);thread.start()
            client=build_opener(ProxyHandler({}));base=f'http://127.0.0.1:{server.server_port}'
            try:
                with client.open(base+'/') as response:
                    self.assertIn('난방 계량기 보정',response.read().decode())
                with client.open(base+'/api/status') as response:
                    self.assertFalse(json.load(response)['enabled'])
                meter.options['enabled']=True
                from urllib.error import HTTPError
                with self.assertRaises(HTTPError) as caught:
                    client.open(Request(base+'/api/capture',data=b'{}'))
                self.assertEqual(caught.exception.code,409)
            finally:
                server.shutdown();server.server_close();thread.join()


if __name__=='__main__':
    unittest.main()
