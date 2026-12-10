(() => {
  const scenario = document.getElementById("forecastDemoScenario");
  const hours = document.getElementById("forecastDemoHours");
  const decision = document.getElementById("forecastDemoDecision");
  const reason = document.getElementById("forecastDemoReason");

  const scenarios = {
    mild: [5, 4, 3, 2, 1, 0],
    frost: [4, 3, 1, -1, -2, -3],
    missing: [],
    offline: [],
  };

  function renderDemo() {
    const temperatures = scenarios[scenario.value] ?? [];
    const firstFrost = temperatures.findIndex(value => value < 0);

    if (temperatures.length !== 6) {
      const fetchFailed = scenario.value === "offline";

      hours.textContent = fetchFailed
        ? "Simuloitu häiriö: sääpalvelua ei tavoiteta."
        : "Ei käyttökelpoista tuntiennustetta.";

      decision.textContent = "Simuloitu varalämmityspyyntö: KYLLÄ";
      decision.className = "status-warning";
      reason.textContent =
        "Säätilannetta ei voida varmistaa. Varalämmitystä pyydetään, " +
        "kunnes käytössä on käyttökelpoinen ennuste.";
      return;
    }

    hours.textContent = temperatures
      .map((value, index) => `+${index + 1} h: ${value} °C`)
      .join(" · ");

    if (firstFrost >= 0) {
      decision.textContent = "Simuloitu ennakkolämmityspyyntö: KYLLÄ";
      decision.className = "status-active";
      reason.textContent =
        `Ensimmäinen pakkastunti on ${firstFrost + 1} tunnin päästä ` +
        `(${temperatures[firstFrost]} °C). Päätös perustuu vain demoennusteeseen.`;
    } else {
      decision.textContent = "Simuloitu ennakkolämmityspyyntö: EI";
      decision.className = "status-success";
      reason.textContent = "Yksikään ennustetunti ei alita 0 °C:ta.";
    }
  }

  scenario.addEventListener("change", renderDemo);
  renderDemo();
})();