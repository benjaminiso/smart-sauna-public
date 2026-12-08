
const mqtt = require("mqtt");

let latestStatus = null;
let lastReceived = 0;

const UNO_TOPIC = "sauna/test/uno";
let latestUnoReading = null;
let lastUnoReceived = 0;

const host = process.env.MQTT_HOST || "localhost";
const port = process.env.MQTT_PORT || "1883";
const username = process.env.MQTT_USERNAME || "mqttuser";
const password = process.env.MQTT_PASSWORD;

if (!password) {
  throw new Error("MQTT_PASSWORD puuttuu. Lataa paikallinen .env ennen käynnistystä.");
}

const client = mqtt.connect(`mqtt://${host}:${port}`, {
  username,
  password,
});
client.on("offline", () => {
    console.log("MQTT offline - waiting to reconnect...");
});

client.on("connect", () => {
    console.log("Web server connected to MQTT!");

    client.subscribe(["sauna/status", UNO_TOPIC]);
});

client.on("message", (topic, message) => {
   if (topic === UNO_TOPIC) {
  try {
    const data = JSON.parse(message.toString());

    if (
      data?.mode !== "physical" ||
      !Number.isFinite(data.temperature) ||
      !Number.isFinite(data.humidity) ||
      data.humidity < 0 ||
      data.humidity > 100
    ) {
      return;
    }

    lastUnoReceived = Date.now();
    latestUnoReading = {
      temperature: data.temperature,
      humidity: data.humidity,
      received_at: new Date(lastUnoReceived).toISOString(),
    };
  } catch {
    console.warn("UNO: virheellinen MQTT-viesti ohitettu.");
  }

  return;
}
    if (topic === "sauna/status") {
        try {
            latestStatus = JSON.parse(message.toString());
            lastReceived = Date.now();
        } catch (error) {
            console.error("Invalid MQTT message:", error);
        }
    }
});

client.on("error", (error) => {
    console.error("MQTT error:", error.message);
});

function getStatus() {
    if (!latestStatus || Date.now() - lastReceived > 15000) {
        return {
            ready: false,
            online: false,
            message: "Waiting for live sauna data"
        };
    }

    return {
        ...latestStatus,
        online: true
    };
}
function getUnoReading() {
  let status = "live";

  if (!client.connected) {
    status = "mqtt_offline";
  } else if (!latestUnoReading) {
    status = "waiting";
  } else if (Date.now() - lastUnoReceived > 15_000) {
    status = "stale";
  }

  return { status, reading: latestUnoReading };
}

module.exports = { getStatus, getUnoReading };
