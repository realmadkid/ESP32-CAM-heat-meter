"""HA discovery and non-retained readings; stale readings expire in HA."""
import json
import threading


def messages(options, payload):
    prefix = "heat_meter/" + options["meter_id"]
    device = {"identifiers": [options["meter_id"]], "name": "난방 열량계",
              "manufacturer": "한국난방관리", "model": "KHM-CM20"}
    result = []
    for key, name, extra in (
        ("kwh", "누적 열사용량", {"unit_of_measurement": "kWh", "device_class": "energy",
                                     "state_class": "total_increasing", "suggested_display_precision": 0}),
        ("read_at", "마지막 정상 판독", {"device_class": "timestamp"}),
    ):
        config = {"name": name, "unique_id": options["meter_id"] + "_" + key,
                  "state_topic": prefix + "/reading", "value_template": "{{ value_json." + key + " }}",
                  "device": device, "expire_after": options["interval_seconds"] * 2 + 120,
                  "json_attributes_topic": prefix + "/reading", **extra}
        result.append((f"homeassistant/sensor/{options['meter_id']}/{key}/config", config, True))
    health = {"name": "판독 상태", "unique_id": options["meter_id"] + "_status",
              "state_topic": prefix + "/status", "device": device, "entity_category": "diagnostic"}
    result.append((f"homeassistant/sensor/{options['meter_id']}/status/config", health, True))
    if payload is not None:
        result.append((prefix + "/reading", payload, False))
    return result


def publish(options, payload=None, status="ok"):
    import paho.mqtt.client as mqtt
    connected = threading.Event()
    failures = []
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id=options["meter_id"] + "_reader")
    client.connect_timeout = 10
    if options.get("mqtt_username"):
        client.username_pw_set(options["mqtt_username"], options.get("mqtt_password", ""))
    if options.get("mqtt_tls", False):
        client.tls_set()

    def on_connect(client, userdata, flags, reason, properties):
        if reason.is_failure:
            failures.append(str(reason))
        connected.set()

    client.on_connect = on_connect
    try:
        client.connect(options["mqtt_host"], options.get("mqtt_port", 1883), keepalive=30)
        client.loop_start()
        if not connected.wait(10) or failures:
            raise RuntimeError("MQTT connection failed")
        pending = messages(options, payload)
        pending.append(("heat_meter/" + options["meter_id"] + "/status", status, False))
        for topic, data, retain in pending:
            info = client.publish(topic, json.dumps(data, ensure_ascii=False) if isinstance(data, dict) else data,
                                  qos=1, retain=retain)
            info.wait_for_publish(timeout=15)
            if not info.is_published():
                raise RuntimeError("MQTT publish timeout")
    finally:
        client.disconnect()
        client.loop_stop()
