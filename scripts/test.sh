#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
docker compose up -d --build --wait
docker compose run --rm test
