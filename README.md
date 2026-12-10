Uusin pika-ohje:
Demon pikakäynnistys Debianilla
Vaatii tmuxin, paikallisen .env-tiedoston ja mqtt-server/ranta_status_bridge.py-tiedoston. Aja projektin juuressa:

bash start-demo.sh && tmux attach -t lampoaly

Vaihda ikkunaa: Ctrl+B, sitten N. Irrota istunnosta sammuttamatta palveluita: Ctrl+B, sitten D. Jos SSH katkeaa, palaa komennolla tmux attach -t lampoaly. Pysäytä kaikki demo-ohjelmat komennolla tmux kill-session -t lampoaly. VM:n uudelleenkäynnistyksen jälkeen aja pikakäynnistys uudelleen.







( TL;DR: 
1. Kopioi .env.example → .env
2. Täytä omat tunnukset
3. lataa .env jokaiseen terminaaliin (set -a; . ./.env; set +a)
4. Käynnistä palvelut järjestyksessä 1→7 )



Kopioi asetuspohja, täytä paikalliset tunnukset, lataa .env jokaisessa terminaalissa ja käynnistä palvelut tässä järjestyksessä. Älä kopioi oikeita tunnuksia ohjeeseen.

Kun Mosquitto on käynnissä ja projektin riippuvuudet on asennettu, aja jokaisessa uudessa Debian-terminaalissa projektin juuressa:

cd ~/smart-sauna-public
set -a
. ./.env
set +a

Tämä lataa oman .env-tiedostosi arvot terminaalista käynnistyville ohjelmille. Lataa näin vain itse luomasi tai tarkistamasi tiedosto, koska Bash tulkitsee sen komentotiedostona. Jos käytät Python-virtuaaliympäristöä, aktivoi se Python-terminaaleissa.

Käynnistä palvelut omissa terminaaleissaan:
Järjestys	Komento
1			python3 mqtt-server/ingestor.py
2			node web/server.js
3			python3 mqtt-server/profile_bridge.py
4			python3 mqtt-server/readiness.py
5			python3 mqtt-server/simulator.py
6			python3 mqtt-server/ranta_simulator.py
7           python3 mqtt-server/ranta_status_bridge.py


_______________________________________________________

Vanhajärjestys:
Järjestys	Komento
1			node web/server.js
2			python3 mqtt-server/ingestor.py
3			python3 mqtt-server/profile_bridge.py
4			python3 mqtt-server/readiness.py
5			python3 mqtt-server/simulator.py
6			python3 opla-controller/opla_simulator.py
7			python3 mqtt-server/ranta_simulator.py

Web-palvelin käynnistetään ensin, koska se alustaa sauna_state-taulun.