#!/bin/bash
set -e

echo "🚀 [Argus Deploy] Packaging codebase into Docker image and deploying..."

# 1. Stop any local host daemon if running
HOST_PIDS=$(pgrep -f "python.*main.py" || true)
if [ -n "$HOST_PIDS" ]; then
    echo "🛑 Stopping local host session (PIDs: $HOST_PIDS)..."
    kill $HOST_PIDS 2>/dev/null || true
    sleep 1
fi

# 2. Build images and deploy via Docker Compose
docker compose up -d --build --force-recreate

# 3. Verify status
echo "🔍 Verifying deployment..."
sleep 2
docker ps --filter "name=argus"

echo "✅ [Argus Deploy] Deployment complete! Containers are running."
