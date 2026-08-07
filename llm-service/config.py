"""Configuration from environment variables. Loads .env if present."""

import os
from pathlib import Path

# Load only llm-service/.env (S1: no repo-root fallback)
try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None
if load_dotenv:
    _local = Path(__file__).resolve().parent / ".env"
    if _local.exists():
        load_dotenv(_local)


def get_env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


# LLM provider: mock | openai | openai_compatible | bedrock | gemini
# - openai: OpenAI API, optional OPENAI_BASE_URL override for self-hosted compatible endpoints.
# - openai_compatible: OpenAI-compatible APIs (Ollama/vLLM/LM Studio); requires OPENAI_BASE_URL.
LLM_PROVIDER = get_env("LLM_PROVIDER", "mock")
LLM_API_KEY = get_env("LLM_API_KEY", "")

# OpenAI and OpenAI-compatible (when LLM_PROVIDER=openai or openai_compatible)
OPENAI_MODEL_ID = get_env("OPENAI_MODEL_ID", "gpt-4o")
OPENAI_BASE_URL = get_env("OPENAI_BASE_URL", "")

# AWS Bedrock (when LLM_PROVIDER=bedrock) – uses AWS credentials from env or IAM role
AWS_REGION = get_env("AWS_REGION", "us-west-2")
BEDROCK_MODEL_ID = get_env("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-20250514-v1:0")

# Google Gemini (when LLM_PROVIDER=gemini) – API key or Vertex with GOOGLE_APPLICATION_CREDENTIALS
GEMINI_MODEL_ID = get_env("GEMINI_MODEL_ID", "gemini-2.0-flash")
# Optional: Vertex AI project/region (if using Vertex instead of AI Studio)
VERTEX_PROJECT_ID = get_env("VERTEX_PROJECT_ID", "")
CLOUD_ML_REGION = get_env("CLOUD_ML_REGION", "")

# Security (S2): when set, all endpoints except /health and /ready require an
# Authorization header exactly equal to this value.
LLM_SERVICE_AUTH_HEADER = get_env("LLM_SERVICE_AUTH_HEADER", "")

# Request body size limit in bytes (S12)
MAX_REQUEST_BODY_BYTES = int(get_env("MAX_REQUEST_BODY_BYTES", "5000000"))

# LLM call timeout (seconds) applied per attempt in the analyzer
LLM_TIMEOUT_SECONDS = float(get_env("LLM_TIMEOUT_SECONDS", "60"))

# Optional path to a file whose contents replace the built-in system prompt preamble
SYSTEM_PROMPT_PATH = get_env("SYSTEM_PROMPT_PATH", "")

# Cost accounting
COST_PER_1K_TOKENS = float(get_env("COST_PER_1K_TOKENS", "0"))

# Incident deduplication window in seconds
DEDUP_WINDOW_SECONDS = int(get_env("DEDUP_WINDOW_SECONDS", "300"))

# Comma-separated reason signatures that should skip LLM analysis
SKIP_KNOWN_SIGNATURES = {v.strip() for v in get_env("SKIP_KNOWN_SIGNATURES", "").split(",") if v.strip()}

# Server
HOST = get_env("HOST", "0.0.0.0")
PORT = int(get_env("PORT", "8000"))

# Browser console / dashboard CORS. Comma-separated origins, or "*" for any.
# Empty (default) keeps CORS disabled for in-cluster-only use.
CORS_ALLOW_ORIGINS = [v.strip() for v in get_env("CORS_ALLOW_ORIGINS", "").split(",") if v.strip()]
