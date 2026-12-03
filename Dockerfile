# syntax=docker/dockerfile:1

# ---- build stage: install dependencies into a virtualenv ----
FROM python:3.13-alpine AS build
# The venv has no pip of its own; the base image's pip installs into it.
RUN python -m venv --without-pip /venv
COPY requirements.txt /tmp/requirements.txt
RUN pip --python /venv/bin/python install --no-cache-dir -r /tmp/requirements.txt

# ---- runtime stage: only the interpreter, the venv and the code ----
FROM python:3.13-alpine AS runtime
# pip is only needed to build; dropping it from the runtime image removes ~13 MB and a tool an attacker could use.
RUN python -m pip uninstall -y pip \
 && addgroup -S -g 10001 app \
 && adduser -S -D -H -u 10001 -G app app
WORKDIR /srv
COPY --from=build /venv /venv
COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY templates/ ./templates/
COPY static/ ./static/
COPY app/ ./app/
ENV PATH=/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
USER 10001:10001
EXPOSE 8000
# Used by docker compose and plain docker on EC2; Kubernetes uses its own probes instead.
# start-period covers the wait for the database and the migration at startup.
HEALTHCHECK --interval=10s --timeout=3s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
