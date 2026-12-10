
const express = require("express");
const sqlite3 = require("sqlite3").verbose();
const path = require("path");
const fs = require("fs");
const saunaMqtt = require("./mqtt");
const rantaWeather = require("./ranta-weather");
const app = express();
const PORT = 3000;

// Database location
const dbPath = path.join(
    __dirname, "..", "database", "sauna.db"
);

// Connect with read and write permissions
const db = new sqlite3.Database(
    dbPath,
    sqlite3.OPEN_READWRITE,
    (err) => {
        if (err) {
            console.error(err.message);
        } else {
            console.log("Connected to sauna database!");
        }
    }
);

db.configure("busyTimeout", 5000);
// Initialize sauna state table
function initializeSaunaState(callback) {
    db.run(
        `CREATE TABLE IF NOT EXISTS sauna_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            is_on INTEGER NOT NULL DEFAULT 0
                CHECK (is_on IN (0, 1)),
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )`,
        (err) => {
            if (err) {
                return callback(err);
            }

            db.run(
                `INSERT OR IGNORE INTO sauna_state (id, is_on)
                 VALUES (1, 0)`,
                callback
            );
        }
    );
}


// =============================
// PROFILE DATABASE INITIALIZATION
// =============================

function initializeProfiles(callback) {
    db.run(
        `CREATE TABLE IF NOT EXISTS profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            target_temperature REAL NOT NULL,
            target_humidity REAL NOT NULL,
            active INTEGER NOT NULL DEFAULT 0,
            sauna_id TEXT NOT NULL DEFAULT 'koti'
                CHECK (sauna_id IN ('koti', 'ranta'))
        )`,
        (err) => {
            if (err) {
                return callback(err);
            }

            db.all(
                "PRAGMA table_info(profiles)",
                (err, columns) => {
                    if (err) {
                        return callback(err);
                    }

                    const hasSaunaId = columns.some(
                        column => column.name === "sauna_id"
                    );

                    if (hasSaunaId) {
                        console.log(
                            "Profile database schema is up to date."
                        );

                        return callback(null);
                    }

                    console.log(
                        "Upgrading profile database..."
                    );

                    db.run(
                        `ALTER TABLE profiles
                         ADD COLUMN sauna_id TEXT
                         NOT NULL DEFAULT 'koti'
                         CHECK (sauna_id IN ('koti', 'ranta'))`,
                        (err) => {
                            if (err) {
                                return callback(err);
                            }

                            console.log(
                                "Profile database upgraded successfully!"
                            );

                            callback(null);
                        }
                    );
                }
            );
        }
    );
}

// Middleware
app.use(express.json());

app.use(express.static(
    path.join(__dirname, "public")
));

// =============================
// SENSOR MEASUREMENTS
// =============================

// Get latest measurement
function getMeasurementSauna(req) {
    const saunaId = req.query.sauna ?? "koti";
    return saunaId === "koti" || saunaId === "ranta" ? saunaId : null;
}

// Tallennetaan vain palvelimen muistiin. Uudelleenkäynnistys palauttaa automatiikan.
let rantaRemoteRequest = false;
let rantaAutomaticEnabled = true;

const rantaSettingsPath = path.join(
    __dirname, "..", "database", "ranta-settings.json"
);

try {
    const settings = JSON.parse(
        fs.readFileSync(rantaSettingsPath, "utf8")
    );

    if (typeof settings.automatic_enabled === "boolean") {
        rantaAutomaticEnabled = settings.automatic_enabled;
    }
} catch (error) {
    if (error.code !== "ENOENT") {
        console.warn("Rantasaunan asetuksia ei voitu lukea:", error.message);
    }
}

app.get("/api/ranta/weather", (req, res) => {
    res.set("Cache-Control", "no-store");
    res.json(rantaWeather.getWeather());
});

app.put("/api/ranta/pipe-heater", (req, res) => {
    const requested = req.body?.remote_requested;

    if (typeof requested !== "boolean") {
        return res.status(400).json({ error: "remote_requested pitää olla true tai false." });
    }

    rantaRemoteRequest = requested;
    res.json({ remote_requested: rantaRemoteRequest });
});
app.put("/api/ranta/frost-protection", (req, res) => {
    const enabled = req.body?.automatic_enabled;

    if (typeof enabled !== "boolean") {
        return res.status(400).json({
            error: "automatic_enabled pitää olla true tai false."
        });
    }

    try {
        fs.writeFileSync(
            rantaSettingsPath + ".tmp",
            JSON.stringify({
                automatic_enabled: enabled
            }, null, 2)
        );

        fs.renameSync(
            rantaSettingsPath + ".tmp",
            rantaSettingsPath
        );

        rantaAutomaticEnabled = enabled;

        res.json({
            automatic_enabled: rantaAutomaticEnabled
        });
    } catch (error) {
        console.error("Asetusten tallennus epäonnistui:", error);

        res.status(500).json({
            error: "Asetusten tallennus epäonnistui."
        });
    }
});
function getRantaFrostProtection(reading) {
    const outlook = rantaWeather.getWeather().frost_outlook?.status;

    const weatherRequest = !rantaAutomaticEnabled ? null
        : outlook === "clear" ? null
            : outlook === "warning" ? "forecast_frost"
                : "forecast_unavailable";
    const savedAt = typeof reading.timestamp === "string"
        ? Date.parse(reading.timestamp.replace(" ", "T") + "Z")
        : NaN;

    if (
        !Number.isFinite(reading.temperature) ||
        !Number.isFinite(savedAt) ||
        Date.now() - savedAt > 15_000
    ) {
        return {
            state: "unknown",
            automatic_enabled: rantaAutomaticEnabled,
            heating_requested: null,
            frost_alarm: null,
            remote_requested: rantaRemoteRequest,
            weather_request: weatherRequest,
            heater_on: null,
        };
    }

    const automaticRequest =
        rantaAutomaticEnabled && reading.temperature < 3;

    return {
        state: "automatic",
        automatic_enabled: rantaAutomaticEnabled,
        heating_requested: automaticRequest,
        remote_requested: rantaRemoteRequest,
        weather_request: weatherRequest,
        heater_on: automaticRequest || weatherRequest !== null || rantaRemoteRequest,
        frost_alarm: reading.temperature < 0,
    };
}





// =============================
// RANTASAUNA READINESS
// =============================

function getRantaReadiness(reading, profile) {
    const TEMP_TOLERANCE = 2;
    const HUMIDITY_TOLERANCE = 5;

    const savedAt = typeof reading.timestamp === "string"
        ? Date.parse(reading.timestamp.replace(" ", "T") + "Z")
        : NaN;

    const fresh =
        Number.isFinite(reading.temperature) &&
        Number.isFinite(reading.humidity) &&
        Number.isFinite(savedAt) &&
        Date.now() - savedAt <= 15000;

    const status = {
        sauna_id: "ranta",
        profile: profile ? profile.name : null,
        temperature: fresh ? reading.temperature : null,
        humidity: fresh ? reading.humidity : null,
        target_temperature: profile
            ? profile.target_temperature : null,
        target_humidity: profile
            ? profile.target_humidity : null,
        temperature_ready: false,
        humidity_ready: false,
        ready: false,
        state: "unknown",
        message: "Data unavailable"
    };

    if (!fresh) {
        return status;
    }

    if (!profile) {
        status.state = "no_profile";
        status.message = "No active profile";
        return status;
    }

    status.temperature_ready =
        Math.abs(
            reading.temperature -
            profile.target_temperature
        ) <= TEMP_TOLERANCE;

    status.humidity_ready =
        Math.abs(
            reading.humidity -
            profile.target_humidity
        ) <= HUMIDITY_TOLERANCE;

    status.ready =
        status.temperature_ready &&
        status.humidity_ready;

    status.state = status.ready
        ? "ready"
        : "not_ready";

    status.message = status.ready
        ? "Sauna ready"
        : "Sauna not ready";

    return status;
}

app.get("/api/latest", (req, res) => {
    const saunaId = getMeasurementSauna(req);
    if (saunaId === null) {
        return res.status(400).json({ error: "Saunan pitää olla koti tai ranta." });
    }

    db.get(
        "SELECT * FROM measurements WHERE sauna_id = ? ORDER BY id DESC LIMIT 1",
        [saunaId],
        (err, row) => {
            if (err) {
                return res.status(500).json({ error: err.message });
            }
            if (saunaId === "ranta") {
                return db.get(
                    "SELECT * FROM profiles WHERE active = 1 AND sauna_id = 'ranta'",
                    (profileErr, profile) => {
                        if (profileErr) {
                            console.error(profileErr.message);

                            return res.json({
                                ...(row || {}),
                                frost_protection: getRantaFrostProtection(row || {}),
                                readiness: {
                                    state: "error",
                                    ready: false,
                                    message: "Profile service unavailable"
                                }
                            });
                        }

                        return res.json({
                            ...(row || {}),
                            frost_protection: getRantaFrostProtection(row || {}),
                            readiness: getRantaReadiness(
                                row || {},
                                profile
                            )
                        });
                    }
                );
            }

            res.json(row || {});
        }
    );
});


// Get latest 20 measurements
app.get("/api/measurements", (req, res) => {
    const saunaId = getMeasurementSauna(req);
    if (saunaId === null) {
        return res.status(400).json({ error: "Saunan pitää olla koti tai ranta." });
    }

    db.all(
        "SELECT * FROM measurements WHERE sauna_id = ? ORDER BY id DESC LIMIT 20",
        [saunaId],
        (err, rows) => {
            if (err) {
                return res.status(500).json({ error: err.message });
            }
            res.json(rows);
        }
    );
});


// =============================
// USER PROFILES
// =============================

// Validate profile information

function getProfileSauna(req) {
    const saunaId = req.query.sauna ?? "koti";

    if (saunaId === "koti" || saunaId === "ranta") {
        return saunaId;
    }

    return null;
}

// Validate profile information
function validProfile(data) {
    return (
        typeof data.name === "string" &&
        data.name.trim().length > 0 &&
        Number.isFinite(data.target_temperature) &&
        data.target_temperature >= 20 &&
        data.target_temperature <= 100 &&
        Number.isFinite(data.target_humidity) &&
        data.target_humidity >= 0 &&
        data.target_humidity <= 100
    );
}

// Get profiles for selected sauna
app.get("/api/profiles", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId) {
        return res.status(400).json({ error: "Invalid sauna" });
    }

    db.all(
        "SELECT * FROM profiles WHERE sauna_id = ? ORDER BY id",
        [saunaId],
        (err, rows) => {
            if (err) {
                return res.status(500).json({ error: err.message });
            }

            res.json(rows);
        }
    );
});

// Get active profile for selected sauna
app.get("/api/profiles/active", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId) {
        return res.status(400).json({ error: "Invalid sauna" });
    }

    db.get(
        "SELECT * FROM profiles WHERE active = 1 AND sauna_id = ?",
        [saunaId],
        (err, row) => {
            if (err) {
                return res.status(500).json({ error: err.message });
            }

            res.json(row || {});
        }
    );
});

// Create new profile
app.post("/api/profiles", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId || !validProfile(req.body)) {
        return res.status(400).json({
            error: "Invalid sauna or profile information"
        });
    }

    const {
        name,
        target_temperature,
        target_humidity
    } = req.body;

    db.run(
        `INSERT INTO profiles
        (name, target_temperature, target_humidity, active, sauna_id)
        VALUES (?, ?, ?, 0, ?)`,
        [
            name.trim(),
            target_temperature,
            target_humidity,
            saunaId
        ],
        function (err) {
            if (err) {
                return res.status(400).json({ error: err.message });
            }

            res.status(201).json({
                message: "Profile created",
                id: this.lastID
            });
        }
    );
});

// Update existing profile
app.put("/api/profiles/:id", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId || !validProfile(req.body)) {
        return res.status(400).json({
            error: "Invalid sauna or profile information"
        });
    }

    const {
        name,
        target_temperature,
        target_humidity
    } = req.body;

    db.run(
        `UPDATE profiles
         SET name = ?,
             target_temperature = ?,
             target_humidity = ?
         WHERE id = ? AND sauna_id = ?`,
        [
            name.trim(),
            target_temperature,
            target_humidity,
            req.params.id,
            saunaId
        ],
        function (err) {
            if (err) {
                return res.status(400).json({ error: err.message });
            }

            if (this.changes === 0) {
                return res.status(404).json({
                    error: "Profile not found"
                });
            }

            res.json({ message: "Profile updated" });
        }
    );
});

// Select active profile independently for each sauna
app.put("/api/profiles/:id/activate", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId) {
        return res.status(400).json({ error: "Invalid sauna" });
    }

    db.run(
        `UPDATE profiles
         SET active = CASE WHEN id = ? THEN 1 ELSE 0 END
         WHERE sauna_id = ?
         AND EXISTS (
             SELECT 1 FROM profiles
             WHERE id = ? AND sauna_id = ?
         )`,
        [
            req.params.id,
            saunaId,
            req.params.id,
            saunaId
        ],
        function (err) {
            if (err) {
                return res.status(500).json({ error: err.message });
            }

            if (this.changes === 0) {
                return res.status(404).json({
                    error: "Profile not found"
                });
            }

            res.json({ message: "Profile activated" });
        }
    );
});

// Delete profile
app.delete("/api/profiles/:id", (req, res) => {
    const saunaId = getProfileSauna(req);

    if (!saunaId) {
        return res.status(400).json({ error: "Invalid sauna" });
    }

    db.run(
        `DELETE FROM profiles
         WHERE id = ? AND active = 0 AND sauna_id = ?`,
        [req.params.id, saunaId],
        function (err) {
            if (err) {
                return res.status(500).json({ error: err.message });
            }

            if (this.changes === 0) {
                return res.status(400).json({
                    error: "Profile not found or currently active"
                });
            }

            res.json({ message: "Profile deleted" });
        }
    );
});


// Get live sauna readiness status
app.get("/api/status", (req, res) => {
    res.json(saunaMqtt.getStatus());
});

app.get("/api/uno/latest", (req, res) => {
    res.set("Cache-Control", "no-store");
    res.json(saunaMqtt.getUnoReading());
});

// =============================
// SAUNA ON/OFF STATE
// =============================

// Get current sauna state
app.get("/api/sauna/state", (req, res) => {
    db.get(
        "SELECT * FROM sauna_state WHERE id = 1",
        (err, row) => {
            if (err) {
                return res.status(500).json({
                    error: err.message
                });
            }

            if (!row) {
                return res.status(404).json({
                    error: "Sauna state not found"
                });
            }

            res.json(row);
        }
    );
});

// Change sauna ON/OFF state
app.put("/api/sauna/state", (req, res) => {

    const is_on = req.body?.is_on;

    // Only accept 0 (OFF) or 1 (ON)
    if (is_on !== 0 && is_on !== 1) {
        return res.status(400).json({
            error: "Sauna state must be 0 or 1"
        });
    }

    db.run(
        `UPDATE sauna_state
         SET is_on = ?,
             updated_at = CURRENT_TIMESTAMP
         WHERE id = 1`,

        [is_on],

        function (err) {
            if (err) {
                return res.status(500).json({
                    error: err.message
                });
            }

            if (this.changes === 0) {
                return res.status(404).json({
                    error: "Sauna state not found"
                });
            }

            res.json({
                message: is_on === 1
                    ? "Sauna turned ON"
                    : "Sauna turned OFF",
                is_on: is_on
            });
        }
    );
});
// =============================
// START SERVER
// =============================

initializeProfiles((err) => {
    if (err) {
        console.error(
            "Failed to initialize profiles:",
            err.message
        );
        process.exit(1);
    }

    console.log("Profiles initialized!");

    initializeSaunaState((err) => {
        if (err) {
            console.error(
                "Failed to initialize sauna state:",
                err.message
            );
            process.exit(1);
        }

        console.log("Sauna state initialized!");

        app.listen(PORT, "0.0.0.0", () => {
            console.log("Smart Sauna web server running!");
            console.log(`Port: ${PORT}`);
            void rantaWeather.startWeather();
        });
    });
});
