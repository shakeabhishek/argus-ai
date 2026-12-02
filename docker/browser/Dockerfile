FROM mcr.microsoft.com/playwright:v1.50.0-noble

USER root
ENV DEBIAN_FRONTEND=noninteractive

# Install Xvfb, x11vnc, noVNC, websockify, and lightweight window manager
RUN apt-get update && apt-get install -y --no-install-recommends \
    xvfb \
    x11vnc \
    novnc \
    websockify \
    fluxbox \
    net-tools \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install matching Playwright 1.62.0 and Chromium
RUN npm install -g playwright@1.62.0 && npx -y playwright@1.62.0 install chromium

WORKDIR /app

# Ensure noVNC default redirect works
RUN ln -s /usr/share/novnc/vnc.html /usr/share/novnc/index.html 2>/dev/null || true

COPY start.sh /app/start.sh
RUN chmod +x /app/start.sh

ENV DISPLAY=:99
ENV PLAYWRIGHT_SERVER_PORT=3000
ENV NOVNC_PORT=6080

EXPOSE 3000 6080

ENTRYPOINT ["/app/start.sh"]
