FROM python:3.12-slim
# curl: morning_cron.sh's POST to /api/morning, and worker-watchdog.sh. cron without its
# recommended mail server drops a job's output, so every job writes its own log (morning_cron.sh
# does). ca-certificates is only recommended by curl and already in the base; named so it stays.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl cron \
  && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# No app code here: docker-compose.yml mounts api/, web/ and apps/ over /app, so a copy would never
# be read, and api/ holds data/ (the board and the chats). .dockerignore lets only these files in.
COPY api/exec-fn.cron /etc/cron.d/exec-fn
RUN chmod 0644 /etc/cron.d/exec-fn
COPY api/entrypoint.sh api/worker-watchdog.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/worker-watchdog.sh
CMD ["/usr/local/bin/entrypoint.sh"]
