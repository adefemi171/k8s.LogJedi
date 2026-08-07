# k8s LogJedi

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./images/k8s_jedi.png" width="600px">
  <img alt="k8s LogJedi – May the logs be with you" src="./images/k8s_jedi.png" width="600px">
</picture>
<br/>

![GitHub code size in bytes](https://img.shields.io/github/languages/code-size/adefemi171/k8s.LogJedi)
![GitHub Workflow Status](https://img.shields.io/github/actions/workflow/status/adefemi171/k8s.LogJedi/ci.yml?branch=main)
![GitHub release (latest by date)](https://img.shields.io/github/v/release/adefemi171/k8s.LogJedi?include_prereleases&sort=semver)
[![Link to documentation](https://img.shields.io/static/v1?label=%F0%9F%93%96&message=Documentation&color=blue)](https://adefemi171.github.io/k8s.LogJedi/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://opensource.org/licenses/Apache-2.0)
[![Go version](https://img.shields.io/github/go-mod/go-version/adefemi171/k8s.LogJedi/main?filename=operator%2Fgo.mod)](https://github.com/adefemi171/k8s.LogJedi)
![GitHub last commit (branch)](https://img.shields.io/github/last-commit/adefemi171/k8s.LogJedi/main)

**May the logs be with you.** Your AI SRE Jedi that reads failures, writes fixes.

An AI-native Kubernetes sidekick that watches failed workloads, collects logs and events, and turns them into clear root-cause analysis (and optional patches) via a FastAPI + Strands LLM service.

**Current features:** Watches Pods, Deployments, Jobs, StatefulSets, DaemonSets, and CronJobs; multi-LLM support (`mock`, `openai`, `openai_compatible`, `bedrock`, `gemini`); Slack / Teams / PagerDuty / Opsgenie notifications; manual (default) or guarded auto-apply; secret redaction and log scrubbing; Prometheus metrics; NetworkPolicy + hardened pods; Helm chart. See [ROADMAP.md](ROADMAP.md) for planned work. Companion UI (landing + live console): [k8s.LogJedi.ui](https://github.com/adefemi171/k8s.LogJedi.ui).

## Table of contents

- [Architecture](#architecture)
- [Quickstart with kind/minikube](#quickstart-with-kindminikube)
- [Testing and validation (full flow)](#testing-and-validation-full-flow)
- [Config options](#config-options)
- [Runbook](#runbook)
- [Architecture decisions](#architecture-decisions)
- [Helm chart](#helm-chart)
- [Repository layout](#repository-layout)
- [Build and deploy](#build-and-deploy)
- [LLM service API](#llm-service-api)
- [Log backend (HTTP / Loki)](#log-backend-http--loki)

## Architecture

- **Operator (Go):** controller-runtime; watches Pods, Deployments, Jobs, StatefulSets, DaemonSets, CronJobs; on failure collects Events + recent/previous logs (+ optional historical logs); redacts secrets; POSTs to LLM service; applies patch (`auto`) or notifies (`manual`).
- **LLM service (Python):** FastAPI `POST /analyze`; Strands agent with structured output; provider from env (`mock` by default in raw manifests).
- **Log backend:** Pluggable (in-cluster K8s API or HTTP/Loki-style).
- **Notifications:** Slack, Microsoft Teams, PagerDuty, Opsgenie (via Secret).
- **Console (optional):** Vue UI at `/console` that reads `GET /analyses` and `GET /reports` after port-forward.

## Quickstart with kind/minikube

### One-command (kind)

```bash
make dev-full
```

Creates Kind cluster `logjedi` if needed, builds/loads images, deploys LLM + operator (mock LLM), waits for readiness, and applies the failing sample.

### Manual steps

**1. Start a cluster**

```bash
# kind
kind create cluster --name logjedi
kubectl cluster-info --context kind-logjedi

# or minikube
minikube start
kubectl config use-context minikube
```

**2. Build and load images**

```bash
make docker-build
kind load docker-image logjedi-llm-service:latest --name logjedi
kind load docker-image logjedi-operator:latest --name logjedi
```

For minikube: `eval $(minikube docker-env)` before `make docker-build`, or push to a registry.

**3. Deploy LLM service, then operator**

```bash
kubectl apply -f llm-service/deploy/
kubectl apply -f operator/config/deploy/
kubectl -n logjedi get pods
```

Raw manifests default to **`LLM_PROVIDER=mock`** (no API key required) and **`APPLY_MODE=manual`**.

**4. Trigger a sample failure**

```bash
kubectl apply -f operator/config/samples/failing-deployment.yaml
```

**5. Inspect results**

```bash
kubectl -n logjedi logs -l app=logjedi-operator -f
kubectl -n logjedi port-forward svc/llm-service 8000:8000
# then: curl http://127.0.0.1:8000/analyses
# or open the Vue console (see companion UI repo) at http://localhost:5173/console
```

### Expected flow

1. Operator detects failure → collects Events + logs → redacts → `POST /analyze`.
2. LLM returns `summary`, `root_cause`, `recommendation`, optional `action` (`k8s_patch`), and `analysis_id`.
3. **`APPLY_MODE=manual` (default):** notify Slack/Teams/PagerDuty/Opsgenie if configured; log a suggested `kubectl patch`. Does **not** apply.
4. **`APPLY_MODE=auto`:** apply filtered strategic-merge patch when policy allows (`AUTO_APPLY_NAMESPACES`, image allowlist, etc.).

## Testing and validation (full flow)

### 1. Cluster and images

- `make dev-full`, or kind/minikube + `make docker-build` + image load as above.
- E2E script: `./scripts/e2e-kind.sh` (expects components already buildable/deployable; polls operator logs and `/analyses`).

### 2. Mock vs OpenAI

**Mock (default):** no Secret needed.

**OpenAI in-cluster:**

```bash
kubectl -n logjedi create secret generic logjedi-llm-openai \
  --from-literal=LLM_API_KEY="$LLM_API_KEY"

kubectl -n logjedi set env deploy/llm-service LLM_PROVIDER=openai OPENAI_MODEL_ID=gpt-4o
kubectl -n logjedi set env deploy/llm-service --from=secret/logjedi-llm-openai
# Or patch env so LLM_API_KEY uses secretKeyRef (see llm-service/deploy/README.md)
kubectl -n logjedi rollout restart deploy/llm-service
```

The Deployment already references Secret `logjedi-llm-openai` as **optional** for `LLM_API_KEY`. Set `LLM_PROVIDER=openai` when the Secret exists.

**Local LLM process (outside cluster):**

```bash
cd llm-service
cp .env.example .env   # set LLM_PROVIDER=openai and LLM_API_KEY
uv sync && uv run uvicorn main:app --host 0.0.0.0 --port 8000
```

Point the operator’s `LLM_SERVICE_URL` at a reachable URL (tunnel / local operator).

### 3. Operator config notes

- `APPLY_MODE` defaults to `manual`. For auto-apply tests, set ConfigMap `APPLY_MODE=auto` and keep `AUTO_APPLY_NAMESPACES=default` so `logjedi` itself is never patched.
- Default `EXCLUDE_NAMESPACES` skips `logjedi`, `kube-system`, `local-path-storage`, and `observability` to avoid analyzing control-plane / demo infra.

### 4. Port-forward and APIs

```bash
kubectl -n logjedi port-forward svc/llm-service 8000:8000
```

| Endpoint | Purpose |
|----------|---------|
| `GET /health`, `GET /ready` | Liveness / readiness (no auth) |
| `GET /analyses` | Recent analyses (newest first) |
| `GET /reports` | Step-by-step audit trail |
| `GET /openapi.json` | OpenAPI schema |
| `POST /analyze` | Analyze a workload (used by the operator) |

Metrics (operator): Service `logjedi-operator-metrics` on `:8080/metrics` (`logjedi_analyze_requests_total`, etc.).

### 5. Live console (optional)

From the UI repo / `k8s_LogJediUI`:

```bash
npm install && npm run dev
# http://localhost:5173/console  (proxies /api → :8000)
```

Requires LLM `CORS_ALLOW_ORIGINS` to include the Vite origin (set in `llm-service/deploy/deployment.yaml` for local console).

## Config options

### Operator (ConfigMap `logjedi-operator-config` + Secret `logjedi-operator-secrets`)

| Variable | Description | Default (raw manifests) |
|----------|-------------|-------------------------|
| `LLM_SERVICE_URL` | Base URL of the LLM service | set on Deployment to in-cluster URL |
| `APPLY_MODE` | `auto` or `manual` | `manual` |
| `LOG_BACKEND_TYPE` | `kubernetes`, `loki`, or `custom_http` | `kubernetes` |
| `LOG_BACKEND_URL` | URL for HTTP/Loki backend | - |
| `LOG_TAIL_LINES` | Recent pod log lines to fetch | `100` |
| `ANALYZE_COOLDOWN_MINUTES` | Minutes before re-analyzing same resource | `15` |
| `DRY_RUN_BEFORE_APPLY` | Server-side dry-run before apply | `false` |
| `MAX_RECENT_LOG_LINES` / `MAX_HISTORICAL_LOG_LINES` | Caps sent to LLM (`0` = no cap) | `500` / `500` |
| `INCLUDE_NODE_EVENTS` | Include node conditions + events | `false` |
| `MAX_NODE_EVENTS` / `MAX_NODE_CONTEXT_NODES` | Caps for node context | `25` / `3` |
| `WATCH_NAMESPACES` | Comma-separated watch list (empty = all) | - |
| `EXCLUDE_NAMESPACES` | Comma-separated exclude list | `logjedi,kube-system,local-path-storage,observability` |
| `AUTO_APPLY_NAMESPACES` | When auto, only apply in these namespaces | `default` |
| `WATCH_LABELS` / `EXCLUDE_LABELS` | Comma-separated `key=value` filters | - |
| `ALLOWED_IMAGE_REGISTRIES` | Allowed image prefixes in auto patches (empty = any) | - |
| `MAX_ANALYZES_PER_HOUR` | Cap analyze calls per hour (`0` = unlimited) | `0` |
| `VERIFY_AFTER_APPLY` / `VERIFY_TIMEOUT` | Revert failed auto-apply after timeout | `false` / `5m` |
| `MAX_REPLICA_DELTA` | Max replica delta in one patch (`0` = off) | `0` |
| `FORBIDDEN_PATCH_ENV_NAMES` | Env names forbidden in patches | - |
| `SLACK_WEBHOOK_URL` / `TEAMS_WEBHOOK_URL` | Webhooks (**Secret**) | - |
| `LLM_SERVICE_AUTH_HEADER` | Operator→LLM `Authorization` value (**Secret**) | - |
| `LOG_BACKEND_AUTH_HEADER` | Log backend auth (**Secret**) | - |
| `PAGERDUTY_ROUTING_KEY` / `OPSGENIE_API_KEY` | Paging (**Secret**) | - |

Non-sensitive settings: ConfigMap. Sensitive values: Secret `logjedi-operator-secrets` (optional `envFrom` on the operator Deployment).

### LLM service (Deployment env / `llm-service/.env`)

| Variable | Description | Default |
|----------|-------------|---------|
| `LLM_PROVIDER` | `mock`, `openai`, `openai_compatible`, `bedrock`, `gemini` | `mock` (raw manifests) |
| `LLM_API_KEY` | OpenAI / Gemini AI Studio key | - (optional Secret `logjedi-llm-openai`) |
| `OPENAI_MODEL_ID` | Model id when using OpenAI-compatible APIs | `gpt-4o` |
| `OPENAI_BASE_URL` | Base URL for Azure / Ollama / vLLM / LM Studio | - |
| `AWS_REGION` / `BEDROCK_MODEL_ID` | Bedrock | `us-west-2` / Claude Sonnet default in code |
| `GEMINI_MODEL_ID` | Gemini model | `gemini-2.0-flash` |
| `LLM_SERVICE_AUTH_HEADER` | Expected `Authorization` (protects all but health/ready) | - |
| `CORS_ALLOW_ORIGINS` | Comma-separated browser origins, or `*` | local Vite origins in raw deploy |
| `MAX_REQUEST_BODY_BYTES` | Reject oversized bodies (413) | `5000000` |
| `LLM_TIMEOUT_SECONDS` | Per-attempt LLM timeout (retried once) | `60` |
| `SYSTEM_PROMPT_PATH` | Override system prompt file | - |
| `DEDUP_WINDOW_SECONDS` | Cache identical failure signatures | `300` |
| `SKIP_KNOWN_SIGNATURES` | Comma-separated reasons to skip LLM | - |
| `COST_PER_1K_TOKENS` | For `usage.estimated_cost_usd` | `0` |
| `HOST` / `PORT` | Bind address | `0.0.0.0` / `8000` |

Copy `llm-service/.env.example` → `llm-service/.env` for local runs. In-cluster, set env on the Deployment (and Secrets for keys). Do **not** rely on a repo-root `.env` inside the image (removed for supply-chain safety).

**Providers:**

- **mock** — fixed analysis; no key; mock does not suggest patches for unsafe auto-apply demos.
- **openai** — `LLM_API_KEY`; optional `OPENAI_MODEL_ID`, `OPENAI_BASE_URL`.
- **openai_compatible** — requires `OPENAI_BASE_URL` (e.g. `http://localhost:11434/v1`); `LLM_API_KEY` often any string.
- **bedrock** — AWS credentials / IRSA; `AWS_REGION`, optional `BEDROCK_MODEL_ID`.
- **gemini** — `LLM_API_KEY` (AI Studio) or `GOOGLE_APPLICATION_CREDENTIALS` (Vertex); optional `GEMINI_MODEL_ID`. Extra: `pip install 'strands-agents[gemini]'` / uv equivalent.

## Runbook

See [RUNBOOK.md](RUNBOOK.md) for troubleshooting: operator not reconciling, LLM returns no action, notifications, unreachable LLM, patch apply failures, empty `/analyses`, Kind thread/seccomp issues.

## Architecture decisions

See [docs/adr/](docs/adr/).

## Helm chart

```bash
helm install logjedi ./charts/logjedi -n logjedi --create-namespace
```

**Examples:**

```bash
# Auto-apply only in default
helm install logjedi ./charts/logjedi -n logjedi --create-namespace \
  --set operatorConfig.applyMode=auto \
  --set operatorConfig.autoApplyNamespaces=default

# OpenAI (create Secret first, or use createSecret for dev only)
kubectl -n logjedi create secret generic logjedi-llm-openai \
  --from-literal=LLM_API_KEY="$LLM_API_KEY"
helm install logjedi ./charts/logjedi -n logjedi --create-namespace \
  --set llmService.provider=openai \
  --set llmService.existingSecret=logjedi-llm-openai
```

**Key values** (see `charts/logjedi/values.yaml`):

| Value | Description | Default |
|-------|-------------|---------|
| `operatorConfig.applyMode` | `auto` or `manual` | `manual` |
| `operatorConfig.autoApplyNamespaces` | Auto-apply scope | `default` |
| `operatorConfig.excludeNamespaces` | Namespaces to skip | `logjedi,kube-system,local-path-storage,observability` |
| `llmService.provider` | LLM provider | `mock` |
| `llmService.existingSecret` | Secret for `LLM_API_KEY` | `""` (set when using openai/gemini) |
| `operatorSecrets.*` | Webhooks / auth / paging keys | empty |
| `networkPolicy.enabled` | Restrict LLM ingress | `true` |
| `serviceMonitor.enabled` | Prometheus Operator scrape | `false` |
| `rbac.namespaced` | Role vs ClusterRole | `false` |

## Repository layout

- `operator/` — Go controller, deploy manifests, samples, CLI (`make build-cli`).
- `llm-service/` — FastAPI + Strands, tests, Dockerfile, deploy, `.env.example`, optional `loki_adapter/`.
- `charts/logjedi/` — Helm chart.
- `scripts/e2e-kind.sh` — Kind smoke E2E.
- `docs/` — ADRs, API contract, security, requirements, release.
- [RUNBOOK.md](RUNBOOK.md), [ROADMAP.md](ROADMAP.md), [CHANGELOG.md](CHANGELOG.md), [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md).

## Build and deploy

- **Prerequisites:** Go (see `operator/go.mod`; Docker builds use the module’s Go version), **Python 3.14**, **[uv](https://docs.astral.sh/uv/)**, Docker, kubectl; Kind or minikube for local E2E.
- `make build` / `make docker-build` / `make deploy` / `make test` / `make build-cli` / `make dev-full`.
- GHCR: workflow on `main` pushes `logjedi-operator` and `logjedi-llm-service` with date-time + `latest` tags.

## LLM service API

- **Auth:** when `LLM_SERVICE_AUTH_HEADER` is set, every route except `/health` and `/ready` requires an exact `Authorization` match; interactive docs are disabled.
- **Analyze:** `POST /analyze` → summary, root cause, recommendation, `analysis_id`, optional patch, optional `usage`.
- **Analyses / reports:** `GET /analyses`, `GET /reports` (in-memory; lost on pod restart).
- **Report outcome:** `POST /report-outcome` — operator callback after apply.
- **OpenAPI:** `GET /openapi.json`.

## Log backend (HTTP / Loki)

When `LOG_BACKEND_TYPE` is `loki` or `custom_http` and `LOG_BACKEND_URL` is set, the operator GETs that URL with `namespace`, `pod`, and `since_minutes`. Response: JSON string array or plain text lines. See `llm-service/loki_adapter/` for a small Loki translator.
