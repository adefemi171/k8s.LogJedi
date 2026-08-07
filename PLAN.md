---
name: K8s LogJedi Operator and LLM Service
overview: An AI-native Kubernetes sidekick that watches your pods, reads the logs, and turns failures into clear fixes—before they become outages. Mono-repo with a Go operator (controller-runtime), pluggable log backends, Python FastAPI + Strands LLM service (mock/OpenAI/Bedrock/Gemini), Slack/Teams notifications, and auto or manual apply.
todos: []
isProject: false
---

# K8s LogJedi: Operator + LLM Service

**Tagline:** An AI-native Kubernetes sidekick that watches your pods, reads the logs, and turns failures into clear fixes—before they become outages.

## Architecture

```mermaid
flowchart TB
  subgraph k8s [Kubernetes Cluster]
    Pods[Pods]
    Deployments[Deployments]
    Jobs[Jobs]
    Events[Events API]
    Operator[K8s LogJedi Operator]
  end

  subgraph logBackends [Log Backends]
    K8sAPI[In-Cluster K8s API]
    HTTPBackend[HTTP/Loki/Fluentd]
  end

  subgraph llmService [LLM Service]
    FastAPI[FastAPI /analyze]
    Strands[Strands Agent]
    LLMClient[Mock / OpenAI / Bedrock / Gemini]
    Health[/health, /ready, OpenAPI]
  end

  subgraph notify [Notifications]
    Slack[Slack Webhook]
    Teams[Teams Webhook]
  end

  Pods --> Operator
  Deployments --> Operator
  Jobs --> Operator
  Events --> Operator
  Operator --> K8sAPI
  Operator --> HTTPBackend
  Operator -->|POST /analyze| FastAPI
  FastAPI --> Strands
  Strands --> LLMClient
  FastAPI --> Health
  FastAPI -->|JSON response| Operator
  Operator -->|APPLY_MODE=auto| Pods
  Operator -->|APPLY_MODE=manual| Slack
  Operator -->|APPLY_MODE=manual| Teams
```



**Flow:** Operator watches Pods/Deployments/Jobs; on failure signals (CrashLoopBackOff, ImagePullBackOff, OOMKilled, failed Jobs, etc.) it collects Events + recent pod logs (K8s API) + optional historical logs (pluggable backend), redacts secrets and `valueFrom` from spec, POSTs to LLM service (optional `LLM_SERVICE_AUTH_HEADER`). Per-resource cooldown and log-size caps apply. LLM service loads config from `.env` (python-dotenv) and supports mock, OpenAI, Bedrock, Gemini. LLM returns summary, root cause, recommendation, and optional `k8s_patch` action. If `APPLY_MODE=auto`, operator optionally dry-runs then applies patch and logs audit; if `manual`, operator notifies Slack/Teams and logs kubectl instructions. Namespace/watch scope configurable via `WATCH_NAMESPACES`, `EXCLUDE_NAMESPACES`, `AUTO_APPLY_NAMESPACES`.

---

## Repository Layout (current: LogSage_Full monorepo)

**Top level:** `LogSage_Full/` (git repo at `/Users/potus-mac/Documents/personal-work/LogSage_Full`)

```
LogSage_Full/
├── README.md                    # Overview of K8s LogJedi + k8s_LogJediUI
├── .gitignore
├── PLAN.md                     # This plan (with all changes documented)
├── k8s_LogJedi/                 # Main application (operator + LLM service)
│   ├── README.md               # Badges, TOC, tagline, architecture, config, quickstart (Helm + Kind)
│   ├── images/
│   │   └── k8s_jedi.png        # Logo (README and branding)
│   ├── _config.yml             # Jekyll: title, baseurl, theme minima, exclude operator/llm-service/charts
│   ├── index.md                # GitHub Pages homepage (quick links + install snippets)
│   ├── Gemfile                 # github-pages gem for Jekyll build
│   ├── CODE_OF_CONDUCT.md      # Contributor Covenant 2.1
│   ├── LICENSE                 # Apache-2.0 (2026 The k8s LogJedi Authors)
│   ├── CONTRIBUTING.md
│   ├── SECURITY.md
│   ├── CHANGELOG.md
│   ├── ROADMAP.md
│   ├── RUNBOOK.md
│   ├── Makefile
│   ├── .golangci.yml           # v2: linters.settings, linters.exclusions.rules
│   ├── docs/
│   ├── .github/
│   │   ├── PULL_REQUEST_TEMPLATE.md   # k8sgpt-style (Closes #, Description, Checklist)
│   │   ├── dependabot.yml             # gomod, pip, github-actions
│   │   └── workflows/
│   │       ├── ci.yml
│   │       ├── build-and-push.yml     # prepare_ci_run, push only non-fork/non-robot
│   │       ├── test.yaml
│   │       ├── golangci_lint.yaml
│   │       ├── semantic_pr.yaml
│   │       ├── release.yml
│   │       └── pages.yaml             # GitHub Pages deploy
│   ├── operator/
│   └── llm-service/
└── k8s_LogJediUI/              # Landing website (Vue 3 + Vite)
    ├── README.md               # Badges, logo, link to main repo
    ├── images/
    │   └── k8s_jedi.png        # Logo for README
    ├── index.html              # Favicon + apple-touch-icon → /k8s_jedi.png
    ├── package.json
    ├── vite.config.ts
    ├── src/
    │   ├── main.ts
    │   ├── App.vue              # Hero, features, architecture, quickstart (Helm + Kind)
    │   ├── index.css
    │   └── env.d.ts
    └── public/
        └── k8s_jedi.png        # App icon (favicon, apple-touch-icon)
```

**Legacy / original layout (inside k8s_LogJedi/):** See full operator and llm-service tree in sections 1–2 below.

---

## 1. Go Operator

### 1.1 Project setup and main.go

- **Layout:** controller-runtime style (no full kubebuilder scaffold): `main.go` uses `ctrl.NewManager()`, gets rest config, builds controller, starts manager.
- **Dependencies:** `sigs.k8s.io/controller-runtime`, `k8s.io/api`, `k8s.io/client-go`; standard `go.mod` with Go 1.21+.
- **Config struct:** Load from env (ConfigMap `logjedi-operator-config`): `LLM_SERVICE_URL`, `LLM_SERVICE_AUTH_HEADER`, `LOG_BACKEND_TYPE`, `LOG_BACKEND_URL`, `APPLY_MODE`, `SLACK_WEBHOOK_URL`, `TEAMS_WEBHOOK_URL`, `LOG_TAIL_LINES`, `ANALYZE_COOLDOWN_MINUTES`, `DRY_RUN_BEFORE_APPLY`, `MAX_RECENT_LOG_LINES`, `MAX_HISTORICAL_LOG_LINES`, `WATCH_NAMESPACES`, `EXCLUDE_NAMESPACES`, `AUTO_APPLY_NAMESPACES`, etc.

### 1.2 Controllers

- **Single workload controller** in `controllers/workload_controller.go`: Reconcile Pods, Deployments, Jobs; failure detection; on failure collect Events + recent logs + optional historical logs, redact spec, call LLM, apply patch or notify.

### 1.3 Log backend abstraction

- **Interface** in `internal/logbackend/interface.go`: `GetHistoricalLogs(ctx, namespace, podName string, since time.Duration) ([]string, error)`.
- **Implementations:** Kubernetes (in-cluster), HTTP/Loki-style when configured.

### 1.4 LLM service client

- **internal/llmclient/client.go** and **types.go**: Request/response structs; POST to `LLM_SERVICE_URL/analyze`, timeout, retry.

### 1.5 Notifier (Slack / Teams)

- **internal/notifier/**: Slack and Teams webhooks; send when `APPLY_MODE=manual` and webhooks set.

### 1.6 Apply logic and security

- Apply only when `APPLY_MODE=auto` and `action.type == "k8s_patch"`; optional dry-run; audit log; same-namespace and allowlist; strategic-merge-patch. Cooldown per resource.

### 1.7 Redaction

- **internal/redact/redact.go**: Redact env secrets and `valueFrom` before sending spec to LLM.

### 1.8 Deployment and Makefile

- **config/deploy/**: operator.yaml, configmap.yaml, rbac.yaml. Makefile: build, docker-build, deploy, test, dev.

---

## 2. Python LLM Service (FastAPI + Strands)

- **Structure:** main.py, models.py, config.py (load_dotenv), services/analyzer.py (_create_agent for mock/openai/bedrock/gemini), routers/, deploy/.
- **POST /analyze**, **GET /health**, **GET /ready**, **GET /openapi.json**. Strands agent with structured output (Pydantic response model).

---

## 3. Past events and logs

- Operator: Events + recent logs (K8s API) + optional historical (LogBackend). LLM prompt separates recent vs historical for root cause.

---

## 4. Developer ergonomics

- README, ROADMAP, RUNBOOK, docs/adr, Makefile (build, test, dev).

---

## 5. Implementation order and current state

**Done (scaffold through post-MVP):** Scaffold; operator core (workload controller, failure detection, Events + logs, redaction, LLM client); LLM service (multi-provider, .env, health/OpenAPI); log backend; notifier and apply (Slack/Teams, cooldown, dry-run, namespace scope, auth header, log caps); deploy and docs.

---

## 6. Post-MVP additions (done)

The following changes were completed after the initial plan:

### 6.1 Code of Conduct and License

- **CODE_OF_CONDUCT.md** – Contributor Covenant 2.1.
- **LICENSE** – Apache-2.0; copyright “2026 The k8s LogJedi Authors”.
- **README** – Updated to reference Code of Conduct, License, and workflow list.

### 6.2 GitHub workflows and CI

- **build-and-push.yml** – Prepare job sets `DATETIME` (UTC tag) and `NON_FORKED_AND_NON_ROBOT_RUN`; push to GHCR only on push to `main` from the same repo (not forks, not renovate/dependabot). Builds and pushes operator and llm-service images with date-time and `latest` tags.
- **test.yaml** – On push/PR to `main`: test-operator (Go vet + test), test-llm-service (uv sync + pytest).
- **golangci_lint.yaml** – On PRs touching `operator/**/*.go`: runs golangci-lint in `operator/` (uses root `.golangci.yml`).
- **semantic_pr.yaml** – Validates PR titles with `amannn/action-semantic-pull-request` (conventional types, subject pattern).
- **pages.yaml** – GitHub Pages: build with **Jekyll** using `actions/jekyll-build-pages@v1` (source `./`, destination `_site`), upload artifact, deploy with `actions/deploy-pages`. **Required (one-time):** Repo → Settings → Pages → Build and deployment → Source: **GitHub Actions**, or workflow fails with "Get Pages site failed".
- **release.yml** – Existing; runs tests and build on tag `v*`.

### 6.3 PR template and Dependabot

- **PULL_REQUEST_TEMPLATE.md** – k8sgpt-style: Closes #, Description, Checklist (style, tests, docs, semantic title), Additional information.
- **dependabot.yml** – `package-ecosystem` for Go set to **`gomod`** (not `go-modules`); directories: `/operator`, `/llm-service`, `/`.

### 6.4 golangci-lint config (v2)

- **.golangci.yml** – Migrated to v2: `version: "2"`; **`linters.settings`** (replacing top-level `linters-settings`) with `govet.enable: [shadow]`; **`linters.exclusions.rules`** (replacing `issues.exclude-rules`) for test-file exclusions. Removed invalid `linters.disable` entries for deprecated linters if needed.

### 6.5 Landing website (k8s_LogJediUI)

- **Location:** `LogSage_Full/k8s_LogJediUI/` (created outside k8s_LogJedi, then moved into LogSage_Full).
- **Stack:** Vue 3, Vite 6, TypeScript.
- **Content:** Single-page site: hero (“May the logs be with you”), what it does (watches, collects, analyzes, remediates, notifies), architecture (Operator, LLM service, log backend, notifications), **quick start** with **Helm** (primary) and **Kind (local testing)** subsections and code blocks, footer with GitHub link.
- **Design:** Dark theme (slate), green accent, DM Sans font.
- **Application icon:** `k8s_jedi.png` as favicon and apple-touch-icon: copy in `public/k8s_jedi.png`, `index.html` has `link rel="icon"` and `link rel="apple-touch-icon"` pointing to `/k8s_jedi.png`. Source image in `images/k8s_jedi.png`.
- **Commands:** `npm run dev`, `npm run build`, `npm run preview`.

### 6.6 LogSage_Full monorepo

- **Path:** `/Users/potus-mac/Documents/personal-work/LogSage_Full`.
- **Created** new folder `LogSage_Full`, moved **k8s_LogJedi** and **k8s_LogJediUI** into it.
- **Git:** `git init` in LogSage_Full; root **README.md** (overview of both projects), **.gitignore** (OS/editor), **PLAN.md** (this file).
- **Layout:** LogSage_Full is the parent repo; k8s_LogJedi and k8s_LogJediUI are subfolders (k8s_LogJedi may retain its own `.git` as a nested repo).

### 6.7 Branding, docs site (Jekyll), and README updates

- **Logo / asset (k8s_jedi.png):**
  - **k8s_LogJedi:** `images/k8s_jedi.png`; README references `![K8s LogJedi](images/k8s_jedi.png)`.
  - **k8s_LogJediUI:** `images/k8s_jedi.png` for README; `public/k8s_jedi.png` for app icon (favicon + apple-touch-icon in `index.html`).
  - Optional at monorepo root: `k8s_Jedi.png` (full-size source); `k8s_Jedi_social_preview.jpg` (1280×640, &lt;1 MB) for **GitHub repo social preview** (Settings → General → Social preview → Upload image).

- **GitHub Pages (k8s_LogJedi) – Jekyll:**
  - **Build:** `actions/jekyll-build-pages@v1`; source `./`, destination `_site`. Pages must be enabled with source **GitHub Actions** in repo Settings.
  - **Site files:** `_config.yml` (title, description, theme `minima`, `url`/`baseurl` for project Pages e.g. `baseurl: "/k8s.LogJedi"`), `index.md` (homepage with quick links to README, docs, and Helm/Kind install snippets), `Gemfile` (gem `github-pages`). Exclude operator, llm-service, charts, .github, etc. from Jekyll so only docs and index are built.
  - **Result:** Root URL serves Jekyll homepage (index); README and docs available via links. Without “GitHub Actions” as source, the site may show raw README instead.

- **k8s_LogJedi README:**
  - **Badges** (shields.io): code size, build (ci.yml), release, docs (GitHub Pages link), License, Go (operator/go.mod), last commit. All point at `adefemi171/k8s.LogJedi`.
  - **Table of contents** after intro, linking to Architecture, Quickstart, Testing and validation, Config options, Runbook, Architecture decisions, Helm chart, Repository layout, Build and deploy, LLM service API, Log backend.
  - Standalone **`[**GitHub**](...)` link removed**; repo link remains in badges and docs link.

- **k8s_LogJediUI README:**
  - **Badges:** code size, License, last commit (currently referencing main repo; change to UI repo if published separately).

---

## Key files (summary)

| Area        | Files                                                                                                                                                                                                                                                                                                                                                                               |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Operator    | operator/main.go, controllers/workload_controller.go, internal/logbackend/, internal/llmclient/client.go (with auth header), internal/notifier/, internal/redact/redact.go (env + valueFrom), internal/config/config.go, config/deploy/operator.yaml, configmap.yaml, rbac.yaml, samples/failing-deployment.yaml |
| LLM service | main.py, models.py, config.py (load_dotenv, all provider vars), services/analyzer.py (_create_agent for mock/openai/bedrock/gemini), routers/analyzer.py, .env.example, Dockerfile, deploy/ |
| Root        | README.md (badges, TOC), ROADMAP.md, RUNBOOK.md, Makefile (build, test, dev), docs/adr/, _config.yml, index.md, Gemfile (Jekyll), images/k8s_jedi.png, CODE_OF_CONDUCT.md, LICENSE, .github/workflows/, .github/PULL_REQUEST_TEMPLATE.md, .github/dependabot.yml |

No CRD is required for the minimal design; the operator watches built-in types only.
