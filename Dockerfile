FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

RUN apt-get update \
    && apt-get install -y --no-install-recommends xvfb x11vnc novnc python3-websockify supervisor python3-venv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# A venv keeps pip away from Debian-managed system packages.
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

COPY session_keeper ./session_keeper
COPY supervisord.conf /etc/supervisor/session-keeper.conf
COPY start-vnc.sh /usr/local/bin/start-vnc.sh

RUN mkdir -p /data/profile /config && chown -R pwuser:pwuser /data /app

USER pwuser
ENV PATH=/opt/venv/bin:$PATH \
    DISPLAY=:99 \
    SCREEN_SIZE=1440x900x24 \
    SESSION_KEEPER_CONFIG=/config/config.yaml \
    PYTHONUNBUFFERED=1

EXPOSE 6080 8787
VOLUME ["/data"]
CMD ["supervisord", "-c", "/etc/supervisor/session-keeper.conf"]
