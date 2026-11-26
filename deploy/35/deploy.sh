#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
fail() { printf '[QUANTAXIS deploy] %s\n' "$*" >&2; exit 2; }

[[ "$(git symbolic-ref --quiet --short HEAD)" == master ]] || fail 'Only the master branch may be deployed.'
[[ -z "$(git status --porcelain)" ]] || fail 'Working tree must be clean; no reset or stash will be performed.'
ORIGIN="$(git remote get-url origin)"
case "$ORIGIN" in
  git@github.com:jinghan99/QUANTAXIS.git|https://github.com/jinghan99/QUANTAXIS.git) ;;
  *) fail 'origin must be the jinghan99/QUANTAXIS fork.' ;;
esac
if [[ "${1:-}" == --check ]]; then
  printf '[QUANTAXIS deploy] Branch, worktree and origin checks passed. No deployment performed.\n'
  exit 0
fi
[[ $# == 0 ]] || fail 'Usage: bash deploy/35/deploy.sh [--check]'
[[ "$ROOT" == /vol2/1000/docker/quantaxis ]] || fail 'Production checkout must be /vol2/1000/docker/quantaxis.'
[[ " $(hostname -I) " == *' 192.168.1.35 '* ]] || fail 'Deployment is restricted to 192.168.1.35.'
[[ -f deploy/35/.env ]] || fail 'Copy deploy/35/.env.example to .env and review it first.'
command -v docker >/dev/null || fail 'Docker is required.'
docker compose version
docker image inspect python:3.11-slim >/dev/null || fail 'Prepare the python:3.11-slim base image before deploying.'
docker image inspect node:26.12.0-bookworm-slim >/dev/null || fail 'Prepare the portal Node build image before deploying.'
docker image inspect nginx:1.31.8-alpine >/dev/null || fail 'Prepare the portal Nginx image before deploying.'

mkdir -p deploy/35/.receipts
STAMP="$(date +%Y%m%d-%H%M%S)"
exec > >(tee -a "deploy/35/.receipts/$STAMP.log") 2>&1
git pull --ff-only origin master
export QUANTAXIS_IMAGE_TAG="$(git rev-parse --short=12 HEAD)"
printf '[QUANTAXIS deploy] master=%s\n' "$(git rev-parse HEAD)"

COMPOSE=(docker compose --env-file deploy/35/.env -f deploy/35/compose.yaml)
"${COMPOSE[@]}" config --quiet
"${COMPOSE[@]}" build --pull=false backend portal
"${COMPOSE[@]}" up -d --wait --wait-timeout 180
"${COMPOSE[@]}" ps --format json | tee "deploy/35/.receipts/$STAMP-containers.json"
printf '[QUANTAXIS deploy] Healthy containers. Inspect /readiness and actual data coverage before enabling business tasks.\n'
