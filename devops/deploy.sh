#!/bin/bash
set -euo pipefail
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$dir/.."
if [ ! -f server/.env ]; then
  echo "Missing server/.env File In $(pwd)"
  exit 1
fi
if command -v sysctl >/dev/null 2>&1; then
  sysctl -w vm.overcommit_memory=1 >/dev/null 2>&1 || true
  sysctl -w vm.swappiness=10 >/dev/null 2>&1 || true
  sysctl -w net.core.somaxconn=4096 >/dev/null 2>&1 || true
  sysctl -w net.ipv4.tcp_max_syn_backlog=4096 >/dev/null 2>&1 || true
  sysctl -w net.ipv6.conf.all.disable_ipv6=1 >/dev/null 2>&1 || true
  sysctl -w net.ipv6.conf.default.disable_ipv6=1 >/dev/null 2>&1 || true
  sysctl -w net.ipv6.conf.lo.disable_ipv6=1 >/dev/null 2>&1 || true
fi
if command -v ufw >/dev/null 2>&1; then
  ufw allow 80/tcp >/dev/null 2>&1 || true
  ufw allow 443/tcp >/dev/null 2>&1 || true
fi
cfg='{"dns":["8.8.8.8","1.1.1.1"],"ipv6":false,"max-concurrent-downloads":2}'
if [ ! -f /etc/docker/daemon.json ] || [ "$(cat /etc/docker/daemon.json)" != "$cfg" ]; then
  mkdir -p /etc/docker
  echo "$cfg" > /etc/docker/daemon.json
  systemctl restart docker
fi
mkdir -p backup
DOCKER_BUILDKIT=1 COMPOSE_DOCKER_CLI_BUILD=1 docker compose --env-file server/.env build
docker compose --env-file server/.env up -d --remove-orphans
docker exec nginx nginx -t >/dev/null 2>&1 && docker exec nginx nginx -s reload >/dev/null 2>&1 || true
docker compose ps