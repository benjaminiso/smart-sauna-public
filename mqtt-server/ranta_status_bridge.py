import json
import os
import time
from urllib.request import urlopen

import paho.mqtt.client as mqtt

URL = "http://127.0.0.1:3000/api/latest?sauna=ranta"
TOPIC = "sauna/ranta/status"

password = os.getenv("MQTT_PASSWORD")
if not password:
    raise SystemExit("Lataa paikallinen .env ennen käynnistystä.")

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set(os.getenv("MQTT_USERNAME", "mqttuser"), password)
client.reconnect_delay_set(1, 10)
client.connect_async(
    os.getenv("MQTT_HOST", "localhost"),
    int(os.getenv("MQTT_PORT", "1883")),
    60,
)
client.loop_start()

print(f"Rantasaunan tilasilta: {TOPIC}", flush=True)

try:
    while True:
        if client.is_connected():
            try:
                with urlopen(URL, timeout=2) as response:
                    row = json.load(response)

                frost = row.get("frost_protection")
                if not isinstance(frost, dict):
                    raise ValueError("API-vastauksesta puuttuu frost_protection")

                status = {"state": "unknown"}
                if row.get("sauna_id") == "ranta" and frost.get("state") == "automatic":
                    status = {
                        "state": "live",
                        "temperature": row.get("temperature"),
                        "humidity": row.get("humidity"),
                        "heater_on": frost.get("heater_on"),
                        "frost_alarm": frost.get("frost_alarm"),
                    }
            except (OSError, ValueError, TypeError, AttributeError) as error:
                print(f"Rantasaunan API-virhe: {error}", flush=True)
                status = {"state": "error"}

            client.publish(TOPIC, json.dumps(status), retain=False)

        time.sleep(3)
except KeyboardInterrupt:
    pass
finally:
    client.disconnect()
    client.loop_stop()