FROM python:3.15-slim

WORKDIR /app

# Security: install Debian fixes that are newer than the base image (Trivy).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Install uv package manager
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install only runtime dependencies from the lock file (no dev tools)
COPY pyproject.toml uv.lock ./
# Install runtime dependencies, then remove pip from the base image: the app
# runs from /opt/venv and never uses pip, and pip ships a vendored setuptools
# 70.3.0 (CVE-2025-47273).
RUN uv sync --locked --no-dev --no-install-project --no-cache --no-build \
    && pip uninstall -y pip

# Only the app modules: no tests, no .env, no local files.
COPY audio_decode.py audio_prep.py auth.py db.py emotion_tags.py main.py mistral_tts.py mock_tts.py schemas.py tracing.py ./

RUN useradd -m -u 1000 appuser
USER appuser

EXPOSE 4444

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "4444"]
