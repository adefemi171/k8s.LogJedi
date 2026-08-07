FROM python:3.14-slim

WORKDIR /app

# Use uv for fast, reproducible installs (binary at root in distroless image).
# Pinned to a version tag (not :latest) for supply-chain safety.
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

COPY pyproject.toml requirements.txt ./
RUN uv pip install --system --no-cache -r requirements.txt
COPY . .

# Run as a non-root user (numeric UID so runAsNonRoot checks pass)
RUN adduser --uid 10001 --disabled-password --gecos "" appuser
USER 10001

EXPOSE 8000
# Use asyncio loop: uvloop can trip RuntimeDefault seccomp (exit 133) in some Kind/containerd setups.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--loop", "asyncio"]
