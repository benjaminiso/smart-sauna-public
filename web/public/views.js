(() => {
    const names = new Set(["koti", "yleiskatsaus", "ranta"]);
    const panels = document.querySelectorAll("[data-view]");
    const links = document.querySelectorAll("#saunaNav a");

    function showView() {
        const requested = location.hash.slice(1);
        const view = names.has(requested) ? requested : "koti";

        for (const panel of panels) {
            panel.hidden = panel.dataset.view !== view;
        }
        for (const link of links) {
            if (link.hash === `#${view}`) {
                link.setAttribute("aria-current", "page");
            } else {
                link.removeAttribute("aria-current");
            }
        }

        if (view === "koti" && typeof Chart !== "undefined") {
            requestAnimationFrame(() => {
                for (const id of ["temperatureChart", "humidityChart"]) {
                    Chart.getChart(id)?.resize();
                }
            });
        }
    }

    function mirror(sourceId, targetId) {
        const source = document.getElementById(sourceId);
        const target = document.getElementById(targetId);
        if (!source || !target) return;

        function update() {
            const text = source.textContent.trim();
            if (target.textContent !== text) target.textContent = text;

            for (const color of ["success", "warning", "error", "inactive"]) {
                const name = `status-${color}`;
                target.classList.toggle(name, source.classList.contains(name));
            }
        }

        new MutationObserver(update).observe(source, {
            childList: true,
            characterData: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["class"],
        });
        update();
    }

    mirror("saunaState", "overviewHomeState");
    mirror("readyTemperature", "overviewHomeTemperature");
    mirror("rantaFrostAlarm", "overviewFrostAlarm");
    mirror("rantaStatus", "overviewRantaStatus");
    mirror("rantaFrostOutlook", "overviewForecast");

    window.addEventListener("hashchange", showView);
    showView();
})();