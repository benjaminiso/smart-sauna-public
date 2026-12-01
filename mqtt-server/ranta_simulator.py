
import argparse
import json
import os
import time
from itertools import cycle
from threading import Event

import paho.mqtt.client as mqtt


TOPIC = "sauna/ranta/sensors"
INTERVAL_SECONDS = 3

WINTER_READINGS = (
    (5.0, 70.0),
    (3.0, 70.0),
    (2.5, 70.0),
    (0.0, 70.0),
    (-0.5, 70.0),
    (-2.0, 70.0),
    (1.0, 70.0),
    (4.0, 70.0),
)

BATHING_READINGS = (
    (20.0, 30.0),
    (30.0, 32.0),
    (40.0, 34.0),
    (50.0, 35.0),
    (60.0, 37.0),
    (70.0, 38.0),
    (75.0, 40.0),
    (75.0, 40.0),
    (75.0, 40.0),
    (80.0, 45.0),
    (80.0, 45.0),
    (70.0, 38.0),
)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        choices=["winter", "bathing"],
        default="winter",
        help="Select Rantasauna simulation mode",
    )

    args = parser.parse_args()

    readings = (
        WINTER_READINGS
        if args.mode == "winter"
        else BATHING_READINGS
    )

    host = os.getenv("MQTT_HOST", "localhost")
    port = int(os.getenv("MQTT_PORT", "1883"))
    username = os.getenv("MQTT_USERNAME", "mqttuser")
    password = os.getenv("MQTT_PASSWORD")

    if not password:
        raise SystemExit(
            "MQTT_PASSWORD puuttuu. Lataa paikallinen .env."
        )

    connected = Event()

    def on_connect(
        client, userdata, flags, reason_code, properties
    ):
        if reason_code == 0:
            connected.set()
            print("MQTT connected", flush=True)
        else:
            connected.clear()
            print(
                f"MQTT connection failed: {reason_code}",
                flush=True,
            )

    def on_disconnect(
        client, userdata, flags, reason_code, properties
    ):
        connected.clear()

        if reason_code != 0:
            print(
                "MQTT offline - waiting to reconnect...",
                flush=True,
            )

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2
    )

    client.username_pw_set(username, password)
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect

    client.reconnect_delay_set(
        min_delay=1,
        max_delay=30,
    )

    client.connect_async(
        host,
        port,
        keepalive=60,
    )

    client.loop_start()

    print(
        f"Rantasauna simulation mode: {args.mode.upper()}",
        flush=True,
    )

    reading_cycle = cycle(readings)

    try:
        while True:
            if not connected.wait(timeout=5):
                continue

            temperature, humidity = next(reading_cycle)

            data = {
                "sauna_id": "ranta",
                "temperature": temperature,
                "humidity": humidity,
                "mode": "simulation",
            }

            try:
                message = client.publish(
                    TOPIC,
                    json.dumps(data),
                    qos=1,
                )

                message.wait_for_publish(timeout=5)

                if message.is_published():
                    print(f"{TOPIC}: {data}", flush=True)
                else:
                    print(
                        "Measurement not acknowledged",
                        flush=True,
                    )

            except (RuntimeError, ValueError):
                print(
                    "Measurement not sent - retrying...",
                    flush=True,
                )

            time.sleep(INTERVAL_SECONDS)

    except KeyboardInterrupt:
        print("\nRantasauna simulator stopped.")

    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
