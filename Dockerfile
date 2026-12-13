# syntax=docker/dockerfile:1.7
# One image, two commands:
#   API:     uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000   (default CMD)
#   Worker:  python -m worker
#   Migrate: alembic upgrade head      (run once per release, not on every start)

ARG PYTHON_VERSION=3.13

FROM python:${PYTHON_VERSION}-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY pyproject.toml requirements.lock ./
# Install only runtime dependencies, at the exact versions in requirements.lock.
RUN python -m venv /opt/venv \
 && python -c "import tomllib;print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > runtime.txt \
 && /opt/venv/bin/pip install -c requirements.lock -r runtime.txt

FROM python:${PYTHON_VERSION}-slim AS runtime
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
RUN groupadd --system --gid 10001 incivra \
 && useradd --system --uid 10001 --gid incivra --no-create-home --shell /usr/sbin/nologin incivra
COPY --from=builder /opt/venv /opt/venv
# Security: apply fixed OS packages, and remove the package installer (pip) and its bundled
# libraries from the final image. Nothing is installed at run time.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && /usr/local/bin/python -m pip uninstall -y pip setuptools wheel \
 && /opt/venv/bin/python -m pip uninstall -y pip setuptools wheel
WORKDIR /srv
COPY --chown=root:root app ./app
COPY --chown=root:root worker ./worker
COPY --chown=root:root migrations ./migrations
COPY --chown=root:root alembic.ini ./
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
