(() => {
  const location = document.getElementById("rantaWeatherLocation");
  const average = document.getElementById("rantaWeatherAverage");
  const fetched = document.getElementById("rantaWeatherFetched");
  const status = document.getElementById("rantaWeatherStatus");
  const frostOutlook = document.getElementById("rantaFrostOutlook");


  const numberFormat = new Intl.NumberFormat("fi-FI", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });

  const dateTimeFormat = new Intl.DateTimeFormat("fi-FI", {
    dateStyle: "short",
    timeStyle: "short",
    timeZone: "Europe/Helsinki",
  });

  function showStatus(message, color = "success") {
    if (status.textContent !== message) {
      status.textContent = message;
    }

    status.classList.remove(
      "status-active",
      "status-inactive",
      "status-success",
      "status-warning",
      "status-error"
    );

    status.classList.add("status-" + color);
  }

  async function refreshWeather() {
    try {
      const response = await fetch("/api/ranta/weather", {
        cache: "no-store",
        signal: AbortSignal.timeout(5000),
      });

      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      const weather = await response.json();

      const outlook = weather.frost_outlook;
      const frostAt = Date.parse(outlook?.first_frost_at);

      if (outlook?.status === "warning" && Number.isFinite(frostAt)) {
        frostOutlook.textContent =
          `Pakkasennakko: alle 0 °C seuraavan 6 tunnin aikana. ` +
          `Ensimmäinen pakkaslukema: ${dateTimeFormat.format(frostAt)} Suomen aikaa.`;
      } else if (outlook?.status === "clear") {
        frostOutlook.textContent = "Pakkasennakko: ei pakkasta seuraavan 6 tunnin ennustetunneilla.";
      } else {
        frostOutlook.textContent = "Pakkasennakko: ajantasaista ennustetta ei ole riittävästi.";
      }

      const forecast = weather.forecast;
      const value = forecast?.average_temperature_c;
      const fetchedAt = Date.parse(forecast?.fetched_at);

      location.textContent = weather.location ?? "";

      average.textContent = Number.isFinite(value)
        ? `${numberFormat.format(value)} °C${weather.stale ? " (aiempi ennuste)" : ""}`
        : "—";

      fetched.textContent = Number.isFinite(fetchedAt)
        ? dateTimeFormat.format(fetchedAt)
        : "—";

      let color = "success";

      if (weather.status === "error") {
        color = "error";
      } else if (
        weather.status === "waiting" ||
        weather.stale ||
        !Number.isFinite(value)
      ) {
        color = "warning";
      }

      showStatus(
        weather.message ??
        `Keskiarvo laskettiin hakuhetkellä ${forecast?.hours_used ?? 0} ennustetunnista.`,
        color
      );

    } catch {

      frostOutlook.textContent = "Pakkasennakko: tietoa ei saatu palvelimelta.";

      showStatus(
        "Ennustetietoa ei saatu palvelimelta. Näkyvät tiedot voivat olla vanhoja.",
        "error"
      );
    } finally {
      setTimeout(refreshWeather, 30_000);
    }
  }

  refreshWeather();
})();