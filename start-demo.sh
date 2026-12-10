#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")"
session=lampoaly

if tmux has-session -t "$session" 2>/dev/null; then
  echo "Demoistunto on jo olemassa: tmux attach -t $session"
  exit 0
fi

for file in .env mqtt-server/ranta_status_bridge.py; do
  if [[ ! -f "$file" ]]; then
    echo "Puuttuu: $file"
    exit 1
  fi
done

if ! systemctl is-active --quiet mosquitto; then
  echo "Käynnistä ensin Mosquitto: sudo systemctl start mosquitto"
  exit 1
fi

# Jos virtuaaliympäristösi on muualla, muuta polku tähän.
python=python3
for candidate in venv/bin/python .venv/bin/python; do
  if [[ -x "$candidate" ]]; then
    python="./$candidate"
    break
  fi
done

# Jokainen ikkuna lataa asetukset itse. Palvelun virhe jää näkyviin.
prefix='set -a; . ./.env || exit 1; set +a;'
suffix='; rc=$?; printf "\nProsessi päättyi (%s).\n" "$rc"; exec bash'

tmux new-session -d -s "$session" -n ingestor -c "$PWD" \
  "$prefix $python mqtt-server/ingestor.py $suffix"
tmux set-option -t "$session" history-limit 500

start() {
  tmux new-window -d -t "$session:" -n "$1" -c "$PWD" \
    "$prefix $2 $suffix"
}

start web "node web/server.js"

# Bridge tarvitsee toimivan web-API:n.
ready=false
for ((i = 0; i < 20; i++)); do
  if curl -fsS --max-time 1 http://127.0.0.1:3000/api/sauna/state >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done

if [[ "$ready" != true ]]; then
  echo "Web-API ei vastannut. Katso web-ikkuna: tmux attach -t $session"
  exit 1
fi

start profiles "$python mqtt-server/profile_bridge.py"
start readiness "$python mqtt-server/readiness.py"
start koti "$python mqtt-server/simulator.py"
start ranta "$python mqtt-server/ranta_simulator.py"
start ranta-status "$python mqtt-server/ranta_status_bridge.py"

echo "Demo käynnistetty. Avaa: tmux attach -t $session"