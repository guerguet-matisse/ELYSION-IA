# Service de sauvegarde : même version de PostgreSQL que la base (pg_dump compatible) + Python pour le chiffrement.
FROM pgvector/pgvector:pg16
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-cryptography \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /state /backups && chown postgres:postgres /state /backups
COPY infrastructure/backup/bkcrypt.py infrastructure/backup/backupd.py /app/
USER postgres
HEALTHCHECK --interval=10m --timeout=10s --start-period=30m --retries=3 CMD ["python3", "/app/backupd.py", "--check"]
ENTRYPOINT ["python3", "-u", "/app/backupd.py"]
