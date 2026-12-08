(() => {
    const values = document.getElementById("unoValues");
    const status = document.getElementById("unoStatus");
    const format = new Intl.NumberFormat("fi-FI", { maximumFractionDigits: 1 });

    const messages = {
        live: "Tuore mittaus",
        waiting: "Odotetaan UNOn ensimmäistä mittausta.",
        stale: "UNOlta ei ole saatu uutta mittausta. Näytetään viimeisin lukema.",
        mqtt_offline: "Web-palvelimen MQTT-yhteys on poikki. Lukema voi olla vanha.",
    };

    function showStatus(text) {
        if (status.textContent !== text) status.textContent = text;
    }

    async function refreshUno() {
        try {
            const response = await fetch("/api/uno/latest", {
                cache: "no-store",
                signal: AbortSignal.timeout(5000),
            });
            if (!response.ok) throw new Error(`HTTP ${response.status}`);

            const data = await response.json();
            const reading = data.reading;
            values.textContent = reading
                ? `${format.format(reading.temperature)} °C · ${format.format(reading.humidity)} % RH`
                : "—";

            showStatus(messages[data.status] ?? "Mittauksen tila ei ole tiedossa.");
        } catch {
            showStatus("Mittauksia ei saatu web-palvelimelta. Lukema voi olla vanha.");
        } finally {
            setTimeout(refreshUno, 3000);
        }
    }

    refreshUno();
})();