#!/bin/bash
set -e
dir="$(cd "$(dirname "$0")" && pwd)"
cd "$dir"
rm -rf .github client dev.py server/.env.example
chmod +x "$dir/devops/deploy.sh"
"$dir/devops/deploy.sh"
chmod +x "$dir/devops/mem.sh"
"$dir/devops/mem.sh"