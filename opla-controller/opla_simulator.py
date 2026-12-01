
import curses
import json
import time
import re
import uuid
from queue import SimpleQueue, Empty
from http.client import HTTPException
from threading import Thread
from urllib.request import urlopen

import paho.mqtt.client as mqtt
import os


# MQTT configuration

BROKER = os.getenv("MQTT_HOST", "localhost")
PORT = int(os.getenv("MQTT_PORT", "1883"))
USERNAME = os.getenv("MQTT_USERNAME", "mqttuser")
PASSWORD = os.getenv("MQTT_PASSWORD")

if not PASSWORD:
    raise SystemExit("MQTT_PASSWORD puuttuu. Lataa paikallinen .env ennen käynnistystä.")

STATUS_TOPIC = "sauna/status"
PREFIX = "sauna/profiles/"
RANTA_PROFILE_LIST = "sauna/ranta/profiles/list"
CONTROL = "sauna/control/"
events = SimpleQueue()

connected = False
latest_status = {}
last_message = 0

RANTA_URL = "http://127.0.0.1:3000/api/latest?sauna=ranta"
WEATHER_URL = "http://127.0.0.1:3000/api/ranta/weather"

def poll_ranta():
    while True:
        try:
            with urlopen(RANTA_URL, timeout=3) as response:
                reading = json.load(response)

            if not isinstance(reading, dict):
                raise ValueError("Invalid Rantasauna response")
            if reading.get("id") is not None and reading.get("sauna_id") != "ranta":
                raise ValueError("Unexpected sauna ID")

            events.put(("ranta_status", reading))
        except (OSError, HTTPException, ValueError):
            events.put(("ranta_status", None))

        time.sleep(3)
def poll_weather():
    while True:
        try:
            with urlopen(WEATHER_URL, timeout=5) as response:
                weather = json.load(response)

            if not isinstance(weather, dict):
                raise ValueError("Invalid weather response")

            events.put(("weather_status", weather))

        except (OSError, HTTPException, ValueError):
            events.put(("weather_status", None))

        time.sleep(30)
# MQTT callbacks

def on_connect(client, userdata, flags, reason_code, properties):
    global connected, latest_status, last_message

    latest_status = {}
    last_message = 0
    if reason_code == 0:
        connected = True
        events.put(("control_reset", {}))
        client.subscribe([(STATUS_TOPIC, 0), (PREFIX + "list", 1), (RANTA_PROFILE_LIST, 1), (PREFIX + "result", 1), (CONTROL + "state", 1), (CONTROL + "result", 1)])
        client.publish(CONTROL + "request", "{}", qos=1)
        client.publish(PREFIX + "request", "{}")
    else:
        connected = False


def on_disconnect(client, userdata, flags, reason_code, properties):
    global connected, latest_status, last_message
    connected = False
    latest_status = {}
    last_message = 0
    events.put(("control_reset", {}))


def on_message(client, userdata, message):
    global latest_status, last_message

    try:
        data = json.loads(message.payload.decode())

        if message.topic == PREFIX + "list" and isinstance(data, list):
            events.put(("list", data))
        elif message.topic == RANTA_PROFILE_LIST and isinstance(data, list):
            events.put(("ranta_list", data))
        elif message.topic == PREFIX + "result" and isinstance(data, dict):
            events.put(("result", data))
        elif message.topic == CONTROL + "state" and isinstance(data, dict):
            if not message.retain and type(data.get("is_on")) is int and data["is_on"] in (0, 1):
                events.put(("control_state", data))
        elif message.topic == CONTROL + "result" and isinstance(data, dict):
            events.put(("control_result", data))
        elif message.topic == STATUS_TOPIC and isinstance(data, dict) and not message.retain:
            latest_status = data
            last_message = time.monotonic()

    except (ValueError, UnicodeDecodeError):
        pass


# Profiles received from MQTT

profiles = []
profile_lists = {"koti": [], "ranta": []}


# OPLA navigation

class OplaController:

    def __init__(self, screen):

        self.screen = screen
        self.page = "home"
        self.selected = 0
        self.history = []

        self.ranta_reading = None
        self.ranta_last_update = None

        self.weather_data = None
        self.weather_last_update = None

        self.sauna_on = None
        self.last_control_state = 0
        self.selected_profile = 0
        self.pending = None
        self.loaded = False
        self.profile_sauna = "koti"
        self.loaded_saunas = set()
        self.last_request = 0

        self.draft = None
        self.edit_step = 0
        self.adding_profile = False

        self.notification = ""

    def write(self, row, text, color=0):
        height, width = self.screen.getmaxyx()

        if row < height - 1 and width > 2:
            self.screen.addnstr(
                row, 1, str(text), width - 2, color
            )

    def open_page(self, page):
        self.history.append((self.page, self.selected))
        self.page = page
        self.selected = 0
        self.notification = ""

    def home(self):
        self.page = "home"
        self.selected = 0
        self.history = []
        self.draft = None
        self.edit_step = 0
        self.notification = ""

    def back(self):
        if self.page == "edit" and self.edit_step > 0:
            self.edit_step -= 1
            return

        if self.page == "edit":
            self.draft = None

        if self.history:
            self.page, self.selected = self.history.pop()
        else:
            self.home()

        self.notification = ""

    def menu_items(self):

        if self.page == "menu":
            return [
                ("Sauna control unavailable" if not self.control_available()
                 else "Turn sauna OFF" if self.sauna_on else "Turn sauna ON"),
                "Profiles",
                "Notifications",
                "Rantasauna"
            ]

        if self.page == "profile_sauna":
            return ["Kotisauna", "Rantasauna"]

        if self.page == "profiles":
            return [p["name"] + (" *" if p["active"] else "") for p in profiles] + [
                "Add profile"
            ]

        if self.page == "profile_options":
            return ["Choose", "Edit", "Delete"]

        if self.page == "delete":
            return ["No", "Yes"]

        return []

    def draw_menu(self, items, start_row=5):

        offset = max(0, self.selected - 10)
        for index in range(offset, min(len(items), offset + 11)):
            item = items[index]

            if index == self.selected:
                self.write(
                    start_row + index - offset,
                    "> " + item,
                    curses.A_REVERSE
                )
            else:
                color = 0
                if self.page == "profiles" and index < len(profiles):
                    if profiles[index]["active"]:
                        color = curses.color_pair(1)
                self.write(start_row + index - offset, "  " + item, color)

    def readiness_display(self, status):
        if not connected:
            return "CONNECTION LOST", "RED", 3
        if not self.control_available():
            return "CONTROL STATE UNAVAILABLE", "RED", 3
        if not status or time.monotonic() - last_message > 15:
            return "NO RECENT SAUNA DATA", "RED", 3
        if status.get("state") == "error":
            return "SERVICE ERROR", "RED", 3
        if status.get("sauna_on") is not self.sauna_on:
            return "WAITING FOR UPDATED STATUS", "ORANGE", 2
        return {
            "off": ("SAUNA OFF", "OFF", 0),
            "heating": ("SAUNA HEATING", "ORANGE", 2),
            "ready": ("SAUNA READY", "GREEN", 1),
            "no_profile": ("NO ACTIVE PROFILE", "ORANGE", 2),
            "unknown": ("STATE UNAVAILABLE", "RED", 3),
        }.get(status.get("state"), ("UNKNOWN STATUS", "RED", 3))

    def draw_home(self):
        status = latest_status.copy()
        self.write(4, "Sauna: " + (("ON" if self.sauna_on else "OFF")
                   if self.control_available() else "UNKNOWN"))
        self.write(5, "MQTT: " + ("ONLINE" if connected else "OFFLINE"),
                   curses.color_pair(1 if connected else 3))

        fresh = connected and time.monotonic() - last_message <= 15
        if fresh and status.get("state") != "error":
            for row, label, key, unit in [
                (7, "Temperature", "temperature", " C"),
                (8, "Humidity", "humidity", " %"),
                (10, "Backend profile", "profile", ""),
                (11, "Target temperature", "target_temperature", " C"),
                (12, "Target humidity", "target_humidity", " %"),
            ]:
                value = status.get(key)
                self.write(row, f"{label}: {value if value is not None else '-'}{unit}")

        message, led, color = self.readiness_display(status)
        self.write(14, message, curses.color_pair(color))
        self.write(15, "LED: " + led, curses.color_pair(color))
        loyly_state = "unknown"

        if (
            fresh
            and self.control_available()
            and status.get("state") != "error"
            and status.get("sauna_on") is self.sauna_on
        ):
            loyly_state = (
                status.get("loyly_status", "unknown")
                if self.sauna_on
                else "disabled"
            )

        loyly_label, loyly_color = {
            "disabled": ("OFF", 0),
            "waiting_for_temperature": ("Waiting", 2),
            "standby": ("Standby", 1),
            "cooldown": ("Cooldown", 2),
            "added": ("Added", 1),
        }.get(loyly_state, ("Unavailable", 0))

        self.write(
            16,
            "Loyly: " + loyly_label,
            curses.color_pair(loyly_color)
        )

        self.write(17, "Press OK to open menu")


    def draw_ranta_readiness(self, readiness):
        readiness = readiness or {}

        target_temp = readiness.get("target_temperature")
        target_humidity = readiness.get("target_humidity")

        if target_temp is not None and target_humidity is not None:
            self.write(
                9,
                f"Target: {target_temp:g} C / {target_humidity:g} %"
            )
        else:
            self.write(9, "Target: --")

        state = readiness.get("state")

        message, color = {
            "ready": ("SAUNA READY", 1),
            "not_ready": ("NOT READY", 2),
            "no_profile": ("NO ACTIVE PROFILE", 0),
            "unknown": ("DATA UNAVAILABLE", 3),
            "error": ("PROFILE SERVICE ERROR", 3),
        }.get(state, ("DATA UNAVAILABLE", 3))

        self.write(
            10,
            message,
            curses.color_pair(color)
        )

    def draw_ranta(self):
        self.write(4, "RANTASAUNA", curses.A_BOLD)
        self.write(5, "Puukiuas - ei etäohjausta")

        if self.ranta_last_update is None:
            self.write(7, "Odotetaan Rantasaunan tietoja...")
            return

        reading = self.ranta_reading
        if reading is None or time.monotonic() - self.ranta_last_update > 10:
            self.write(7, "Rantasaunan API ei vastaa", curses.color_pair(3))
            return

        if reading.get("id") is None:
            self.write(7, "Ei vielä tallennettuja mittauksia")
            return

        self.write(7, f"Lämpötila: {reading.get('temperature', '-')} C")
        self.write(8, f"Ilmankosteus: {reading.get('humidity', '-')} %")

        self.draw_ranta_readiness(reading.get("readiness"))

        protection = reading.get("frost_protection") or {}
        if protection.get("state") != "automatic":
            self.write(11, "Mittaus ei ole ajan tasalla",
                       curses.color_pair(3))
            self.write(12, "Putkilämmitin: ei tiedossa")
            self.write(13, "Pakkashälytys: ei tiedossa")
            return

        heater_on = protection.get("heater_on") is True
        frost_alarm = protection.get("frost_alarm") is True

        automatic_enabled = protection.get("automatic_enabled")
        remote_requested = protection.get("remote_requested")

        automatic_text = (
            "Käytössä" if automatic_enabled is True
            else "Pois käytöstä" if automatic_enabled is False
            else "Ei tiedossa"
        )

        remote_text = (
            "Aktiivinen" if remote_requested is True
            else "Ei aktiivinen" if remote_requested is False
            else "Ei tiedossa"
        )

        self.write(12, "Putkilämmitin (sim.): " + ("PÄÄLLÄ" if heater_on else "POIS"))

        self.write(13, "PAKKASHÄLYTYS" if frost_alarm else "Ei pakkashälytystä",
                   curses.color_pair(3 if frost_alarm else 1))

        self.write(15, "Automatiikka: " + automatic_text)
        self.write(16, "Etälämmitys: " + remote_text)
    def draw_edit(self):

        fields = [
            "Profile name",
            "Target temperature",
            "Target humidity"
        ]

        self.write(4, "ADD PROFILE" if self.adding_profile
                   else "EDIT PROFILE")

        self.write(6, "Step {}/3".format(self.edit_step + 1))
        self.write(8, fields[self.edit_step])

        if self.edit_step == 0:
            value = self.draft["name"]

        elif self.edit_step == 1:
            value = str(self.draft["target_temperature"]) + " C"

        else:
            value = str(self.draft["target_humidity"]) + " %"

        self.write(10, "< " + value + " >", curses.A_BOLD)

        if self.edit_step == 2:
            self.write(13, "OK to save")
        else:
            self.write(13, "OK to continue")
        if self.edit_step == 0:
            self.write(15, "- / + changes name number")

    def draw_notifications(self):
        self.write(4, "NOTIFICATIONS", curses.A_BOLD)

        now = time.monotonic()
        status = latest_status.copy()
        warnings = []

        # Kotisauna

        self.write(6, "KOTISAUNA", curses.A_BOLD)

        message, led, color = self.readiness_display(status)

        if color == 3:
            message = "Sauna status unknown"

        self.write(7, message, curses.color_pair(color))

        # Connection and Kotisauna checks

        if not connected:
            warnings.append(("Connection lost", 3))

        else:
            sensor_fresh = (
                bool(status)
                and now - last_message <= 15
                and status.get("state") not in ("error", "unknown")
                and status.get("temperature") is not None
                and status.get("humidity") is not None
            )

            if not sensor_fresh:
                warnings.append(("Kotisauna data unavailable", 3))

            if not self.control_available():
                warnings.append(("Sauna control unavailable", 3))

        # Rantasauna checks

        reading = self.ranta_reading

        ranta_fresh = (
            reading is not None
            and self.ranta_last_update is not None
            and now - self.ranta_last_update <= 10
            and reading.get("id") is not None
            and reading.get("temperature") is not None
            and reading.get("humidity") is not None
            and (reading.get("frost_protection") or {}).get("state")
                == "automatic"
        )

        if not ranta_fresh:
            warnings.append(("Rantasauna data unavailable", 3))
            warnings.append(("Frost protection unknown", 3))

        else:
            protection = reading.get("frost_protection") or {}

            if protection.get("frost_alarm") is True:
                warnings.append(("Rantasauna frost alarm!", 3))

            if protection.get("automatic_enabled") is False:
                warnings.append(("Frost protection disabled", 2))

            elif protection.get("automatic_enabled") is not True:
                warnings.append(("Frost protection unknown", 3))

        # Rantasauna weather forecast

        self.write(9, "RANTASAUNA - FORECAST", curses.A_BOLD)

        weather = self.weather_data
        average = None
        weather_warning = None

        if self.weather_last_update is None:
            weather_warning = "Waiting for weather data"

        elif (
            weather is None
            or now - self.weather_last_update > 45
        ):
            weather_warning = "Weather forecast unavailable"

        elif weather.get("status") == "error":
            weather_warning = "Weather forecast unavailable"

        elif weather.get("stale"):
            weather_warning = "Weather forecast outdated"

        else:
            forecast = weather.get("forecast") or {}
            value = forecast.get("average_temperature_c")

            if type(value) in (int, float):
                average = value
            else:
                weather_warning = "Waiting for weather data"

        if average is not None:
            self.write(10, f"Forecast: {average:.1f} ° C")

            if average < 0:
                self.write(
                    11,
                    "Freezing weather expected",
                    curses.color_pair(2)
                )

            else:
                self.write(
                    11,
                    "Average at or above freezing",
                    curses.color_pair(1)
                )

        else:
            self.write(10, "Forecast: -- ° C")

        if weather_warning:
            warnings.append((weather_warning, 2))

        # Simplified system status

        self.write(13, "SYSTEM STATUS", curses.A_BOLD)

        if not warnings:
            self.write(
                14,
                "All systems OK",
                curses.color_pair(1)
            )

        else:
            warnings.sort(key=lambda item: item[1], reverse=True)

            for row, (warning, color) in enumerate(warnings, start=14):
                self.write(row, warning, curses.color_pair(color))

    def draw(self):

        self.screen.erase()

        self.write(0, "==============================")
        self.write(1, "          LAMPOALY", curses.A_BOLD)
        self.write(2, "==============================")

        if self.page == "home":
            self.draw_home()

        elif self.page == "menu":
            self.write(4, "MAIN MENU")
            self.draw_menu(self.menu_items(), 6)

        elif self.page == "ranta":
            self.draw_ranta()

        elif self.page == "profile_sauna":
            self.write(4, "SELECT SAUNA")
            self.draw_menu(self.menu_items(), 6)

        elif self.page == "profiles":
            heading = "KOTI PROFILES" if self.profile_sauna == "koti" else "RANTA PROFILES"
            self.write(4, heading if self.loaded else "WAITING FOR PROFILES")
            self.draw_menu(self.menu_items(), 6)

        elif self.page == "profile_options":
            profile = self.profile()

            self.write(4, profile["name"], curses.A_BOLD)
            self.write(6, "Temperature: {} C".format(
                profile["target_temperature"]
            ))
            self.write(7, "Humidity: {} %".format(
                profile["target_humidity"]
            ))

            self.draw_menu(self.menu_items(), 9)

        elif self.page == "edit":
            self.draw_edit()

        elif self.page == "delete":
            self.write(4, "DELETE PROFILE?")
            self.write(6, self.profile()["name"])
            self.draw_menu(self.menu_items(), 8)

        elif self.page == "notifications":
            self.draw_notifications()

        if self.notification:
            self.write(19, self.notification)

        self.write(21, "==============================")
        self.write(22, "H:HOME B:BACK -:MINUS +:PLUS")
        self.write(23, "ENTER:OK Q:QUIT")

        self.screen.refresh()

    def start_edit(self, adding=False):

        self.adding_profile = adding
        self.edit_step = 0

        if adding:
            number = 1
            prefix = "Koti" if self.profile_sauna == "koti" else "Ranta"
            names = {p["name"] for items in profile_lists.values() for p in items}
            while f"{prefix} {number}" in names:
                number += 1
            self.draft = {"name": f"{prefix} {number}",
                          "target_temperature": 80,
                          "target_humidity": 45}
        else:
            self.draft = self.profile().copy()

        self.open_page("edit")

    def adjust(self, direction):

        if self.page == "edit":

            if self.edit_step == 0:

                name = self.draft["name"]
                match = re.search(r"\d+", name)
                if match:
                    number = max(1, min(999, int(match.group()) + direction))
                    self.draft["name"] = name[:match.start()] + str(number) + name[match.end():]
                else:
                    self.draft["name"] = name + " 1"

            elif self.edit_step == 1:
                self.draft["target_temperature"] = max(
                    20, min(100,
                           self.draft["target_temperature"] + direction)
                )

            elif self.edit_step == 2:
                self.draft["target_humidity"] = max(
                    0, min(100,
                           self.draft["target_humidity"] + direction)
                )

            return

        items = self.menu_items()

        if items:
            self.selected = (
                self.selected + direction
            ) % len(items)

    
    def profile(self):
        return next((p for p in profiles if p["id"] == self.selected_profile), None)

    def control_available(self):
        return (connected and self.sauna_on is not None
                and time.monotonic() - self.last_control_state <= 15)

    def send_control(self):
        if not self.control_available():
            self.notification = "Sauna control unavailable"
            return
        request_id = uuid.uuid4().hex
        payload = {"is_on": 0 if self.sauna_on else 1, "request_id": request_id}
        result = client.publish(CONTROL + "set", json.dumps(payload), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            self.notification = "Could not send sauna command"
            return
        self.pending = (request_id, "control", time.monotonic())
        self.notification = "Waiting for backend..."

    def send(self, action, data):
        if not connected or not self.loaded:
            self.notification = "Profile service unavailable"
            return
        request_id = uuid.uuid4().hex
        payload = dict(data, request_id=request_id,
                       sauna_id=self.profile_sauna)
        result = client.publish(PREFIX + action, json.dumps(payload), qos=1)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            self.notification = "Could not send request"
            return
        self.pending = (request_id, action, time.monotonic())
        self.notification = "Waiting for backend..."

    def save_profile(self):
        self.send("create" if self.adding_profile else "update", self.draft)

    def process_events(self):
        global profiles
        while True:
            try:
                kind, data = events.get_nowait()
            except Empty:
                break
            if kind == "ranta_status":
                self.ranta_reading = data
                self.ranta_last_update = time.monotonic()
                continue
            if kind == "weather_status":
                self.weather_data = data
                self.weather_last_update = time.monotonic()
                continue
            if kind == "control_reset":
                self.loaded_saunas.clear()
                self.loaded = False
                self.sauna_on = None
                self.last_control_state = 0
            elif kind == "control_state":
                self.sauna_on = data["is_on"] == 1
                self.last_control_state = time.monotonic()
            elif kind == "control_result":
                if self.pending and self.pending[1] == "control" and data.get("request_id") == self.pending[0]:
                    self.pending = None
                    if data.get("success"):
                        self.sauna_on = None
                        self.home()
                    self.notification = data.get("message", "Unknown result")
                    client.publish(CONTROL + "request", "{}", qos=1)
            elif kind in ("list", "ranta_list"):
                sauna_id = "koti" if kind == "list" else "ranta"
                profile_lists[sauna_id] = data
                self.loaded_saunas.add(sauna_id)
                if sauna_id != self.profile_sauna:
                    continue
                old_id = (profiles[self.selected]["id"]
                          if self.page == "profiles" and self.selected < len(profiles) else None)
                profiles = data
                self.loaded = True
                if self.page == "profiles":
                    self.selected = next((i for i, p in enumerate(profiles) if p["id"] == old_id), len(profiles))
                if self.page in ("profile_options", "delete", "edit") and not (self.page == "edit" and self.adding_profile) and self.profile() is None:
                    self.home()
                    self.notification = "Profile no longer exists"
            elif kind == "result" and self.pending and self.pending[1] != "control" and data.get("request_id") == self.pending[0]:
                action = self.pending[1]
                self.pending = None
                if data.get("success"):
                    self.home()
                self.notification = data.get("message", "Unknown result")
                client.publish(PREFIX + "request", "{}")
        if not connected:
            self.loaded_saunas.clear()
            self.loaded = False
        now = time.monotonic()
        if connected and now - self.last_request >= 5:
            client.publish(PREFIX + "request", "{}")
            client.publish(CONTROL + "request", "{}", qos=1)
            self.last_request = now
        if self.pending and now - self.pending[2] > 12:
            action = self.pending[1]
            self.pending = None
            if action == "control":
                self.sauna_on = None
                self.notification = "Result unknown; checking sauna state"
                client.publish(CONTROL + "request", "{}", qos=1)
            else:
                self.notification = "Result unknown; check profiles before retry"
                client.publish(PREFIX + "request", "{}")

    def confirm(self):
        global profiles

        if self.page == "home":
            self.open_page("menu")

        elif self.page == "menu":

            if self.selected == 0:
                self.send_control()

            elif self.selected == 1:
                self.open_page("profile_sauna")

            elif self.selected == 2:
                self.open_page("notifications")

            elif self.selected == 3:
                self.open_page("ranta")

        elif self.page == "profile_sauna":
            self.profile_sauna = "koti" if self.selected == 0 else "ranta"
            profiles = profile_lists[self.profile_sauna]
            self.loaded = self.profile_sauna in self.loaded_saunas
            self.selected_profile = 0
            self.open_page("profiles")
            if connected:
                client.publish(PREFIX + "request", "{}", qos=1)

        elif self.page == "profiles":

            if not self.loaded or not connected:
                self.notification = "Waiting for profile service"
                return
            if self.selected == len(profiles):
                self.start_edit(adding=True)
            else:
                self.selected_profile = profiles[self.selected]["id"]
                self.open_page("profile_options")

        elif self.page == "profile_options":

            if self.selected == 0:
                self.send("activate", {"id": self.selected_profile})

            elif self.selected == 1:
                self.start_edit()

            elif self.selected == 2:

                if self.profile()["active"]:
                    self.notification = "Cannot delete active profile"
                else:
                    self.open_page("delete")

        elif self.page == "edit":

            if self.edit_step < 2:
                self.edit_step += 1
            else:
                self.save_profile()

        elif self.page == "delete":

            if self.selected == 1:

                self.send("delete", {"id": self.selected_profile})

            else:
                self.back()

    def run(self):

        curses.curs_set(0)
        curses.start_color()
        curses.use_default_colors()

        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_YELLOW, -1)
        curses.init_pair(3, curses.COLOR_RED, -1)

        self.screen.keypad(True)
        self.screen.timeout(200)

        while True:

            self.process_events()
            self.draw()
            key = self.screen.getch()

            if key in (ord("q"), ord("Q")):
                break

            elif self.pending:
                continue

            elif key in (ord("h"), ord("H")):
                self.home()

            elif key in (ord("b"), ord("B")):
                self.back()

            elif key in (ord("-"), curses.KEY_LEFT,
                         curses.KEY_UP):
                self.adjust(-1)

            elif key in (ord("+"), ord("="),
                         curses.KEY_RIGHT, curses.KEY_DOWN):
                self.adjust(1)

            elif key in (10, 13, curses.KEY_ENTER):
                self.confirm()


def main(screen):
    controller = OplaController(screen)

    Thread(target=poll_ranta, daemon=True).start()
    Thread(target=poll_weather, daemon=True).start()

    controller.run()


# Start MQTT connection

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

client.username_pw_set(USERNAME, PASSWORD)

client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.on_message = on_message

client.reconnect_delay_set(min_delay=1, max_delay=30)
client.connect(BROKER, PORT, 60)
client.loop_start()

try:
    curses.wrapper(main)

except KeyboardInterrupt:
    pass

finally:
    client.disconnect()
    client.loop_stop()
