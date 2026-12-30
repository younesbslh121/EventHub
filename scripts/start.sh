#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
docker compose up -d --build --wait
printf '\nEventHub : http://localhost:8088\nCompte participant : attendee@eventhub.local / EventHub2026!\n'
