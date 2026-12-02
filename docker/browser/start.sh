#!/usr/bin/env bash
set -e

echo "============================================================"
echo "👁️⚡️ ARGUS BROWSER SIDECAR SERVICE"
echo "============================================================"

# Clean up stale locks if container was previously terminated
rm -f /tmp/.X99-lock /tmp/.X11-unix/X99 2>/dev/null || true

# 1. Start Xvfb (Virtual Framebuffer on DISPLAY=:99)
echo "🖥️ Starting Xvfb on display :99 (1280x800x24)..."
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp &
sleep 1

# 2. Start lightweight window manager
if command -v fluxbox >/dev/null 2>&1; then
    echo "🪟 Starting Fluxbox window manager..."
    fluxbox &
fi

# 3. Start x11vnc on port 5900
echo "📡 Starting x11vnc server on port 5900..."
x11vnc -display :99 -forever -shared -rfbport 5900 -nopw -quiet &

# 4. Start noVNC web viewer on port 6080
echo "🌐 Starting noVNC HTML5 viewer on port 6080..."
echo "👀 Peep in at: http://localhost:6080/vnc.html"
websockify --web /usr/share/novnc 6080 localhost:5900 &

# 5. Launch Playwright Server
echo "🚀 Launching Playwright server on port 3000..."
exec npx -y playwright@1.62.0 run-server --port 3000 --host 0.0.0.0
