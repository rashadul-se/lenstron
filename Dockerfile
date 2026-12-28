# ONE image for the whole system (Fedora). It holds the database, business-rules and UI code and starts the tier named in ROLE:
#   ROLE=all (default)  all three tiers in one container: Render's free plan, or `podman run`
#   ROLE=store|core|web one tier per container: compose.yaml and Kubernetes
# Build from the repository root:  podman build -t dfot .        (Render finds this file by itself)
ARG FEDORA_VERSION=44
FROM registry.fedoraproject.org/fedora:${FEDORA_VERSION}
LABEL org.opencontainers.image.title="dFoT (database + business rules + UI)"

# Fedora's own signed packages (no pip, no compiler in the image).
RUN dnf -y --setopt=install_weak_deps=False --setopt=tsflags=nodocs install python3 python3-flask python3-jinja2 python3-numpy python3-networkx python3-pillow python3-cryptography python3-defusedxml python3-requests python3-gunicorn python3-boto3 \
 && dnf clean all && rm -rf /var/cache/dnf /var/log/dnf*

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app ROLE=all
WORKDIR /app
COPY common/dfot_common /app/dfot_common
COPY store/dfot_store /app/dfot_store
COPY core/dfot_core /app/dfot_core
COPY web/dfot_web /app/dfot_web
COPY docker/start.sh docker/persist.py /app/
# Folders for the database (/app/data when ROLE=all, /data for ROLE=store) and for local backups (/backup). Owned by the
# unprivileged user, so a fresh named volume mounted there is writable too.
RUN chmod 0755 /app/start.sh && mkdir -p /app/data /data /backup && chown 10001:0 /app/data /data /backup && chmod 0770 /app/data /data /backup
USER 10001
CMD ["/app/start.sh"]
EXPOSE 10000 8080 8001 8002
