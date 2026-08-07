# k8s LogJedi Runbook

Short procedures for common operational issues. See also [README.md](README.md) and [ROADMAP.md](ROADMAP.md).

---

## Operator not reconciling

**Symptoms:** Failed workloads do not trigger analysis; no “LLM analysis received” in operator logs.

**Checks:**

1. **Operator running:** `kubectl -n logjedi get pods -l app=logjedi-operator`.
2. **RBAC:** ClusterRole needs get/list/watch/(patch where needed) on pods, pods/log, events, nodes (optional), deployments, statefulsets, daemonsets, jobs, cronjobs.  
   `kubectl get clusterrole logjedi-operator -o yaml`
3. **Namespace filter:** `WATCH_NAMESPACES` / `EXCLUDE_NAMESPACES` in ConfigMap `logjedi-operator-config`. Defaults exclude `logjedi`, `kube-system`, `local-path-storage`, `observability`.
4. **Cooldown:** Same resource skipped until `ANALYZE_COOLDOWN_MINUTES` elapses.
5. **Logs:** `kubectl -n logjedi logs -l app=logjedi-operator --tail=200`

**Actions:** Fix RBAC or namespace config; confirm LLM reachable; `kubectl -n logjedi rollout restart deployment/logjedi-operator`.

---

## LLM returns no action / mock-only responses

**Symptoms:** Analysis received but no useful patch, or summary still says “Mock analysis…”.

**Checks:**

1. **Provider:** `kubectl -n logjedi exec deploy/llm-service -- printenv LLM_PROVIDER` — must be `openai` (or other real provider), not `mock`.
2. **API key Secret:** `kubectl -n logjedi get secret logjedi-llm-openai` when using OpenAI.
3. **APPLY_MODE:** In `manual`, patches are only suggested (notifications / logs), never applied.
4. **Mock behavior:** Mock intentionally returns no patch in several cases (safe default).

**Actions:** Set `LLM_PROVIDER` + Secret as in [llm-service/deploy/README.md](llm-service/deploy/README.md). For real models that omit patches, tighten prompts (`SYSTEM_PROMPT_PATH`) or accept manual remediation from `recommendation`.

---

## `/analyses` empty despite “LLM analysis received”

**Symptoms:** Operator succeeds, but `GET /analyses` returns `[]`.

**Checks:**

1. Hitting the **current** LLM pod (restart clears in-memory store).
2. LLM logs for `can't start new thread` or background-task errors (fixed by persisting analyses synchronously; rebuild/redeploy if on an old image).
3. Auth: if `LLM_SERVICE_AUTH_HEADER` is set, pass the same `Authorization` header on `curl` / console.

**Actions:** Redeploy a current `logjedi-llm-service` image; port-forward again; trigger a new failure after cooldown.

---

## Slack / Teams / PagerDuty / Opsgenie not receiving messages

**Symptoms:** Analysis runs, no chat/page.

**Checks:**

1. Values live in Secret **`logjedi-operator-secrets`**, not the ConfigMap:  
   `kubectl -n logjedi get secret logjedi-operator-secrets -o yaml` (decode as needed).
2. **APPLY_MODE:** Notifiers run in `manual`, and optionally after apply in `auto` when configured.
3. Operator logs for notification errors.
4. Webhook validity with a manual `curl` test.

**Actions:** Fix Secret keys; restart operator after changes.

---

## LLM service unreachable or CrashLoop

**Symptoms:** Operator “LLM analyze failed”; LLM pod not Ready.

**Checks:**

1. `kubectl -n logjedi get pods,svc -l app=llm-service`
2. `LLM_SERVICE_URL` on the operator → `http://llm-service.logjedi.svc.cluster.local:8000`
3. NetworkPolicy: raw deploy allows operator + same-namespace + port-forward; Helm may be stricter.
4. Resources / OOM: `kubectl -n logjedi describe pod -l app=llm-service`
5. **Kind + threads:** If logs show `RuntimeError: can't start new thread`, ensure pod `seccompProfile` is not blocking threads (`Unconfined` in raw `llm-service/deploy` for Kind). Plain `python:3.14` threads work; hardened `RuntimeDefault` on some Kind nodes does not.

**Actions:** Fix service/URL/policy; raise memory; adjust seccomp for the runtime; confirm `/health` via port-forward or in-cluster `wget`/`curl`.

---

## Patch apply failed (auto mode)

**Symptoms:** Dry-run or apply errors in operator logs.

**Checks:**

1. `DRY_RUN_BEFORE_APPLY`, `AUTO_APPLY_NAMESPACES`, `ALLOWED_IMAGE_REGISTRIES`, `MAX_REPLICA_DELTA`, `FORBIDDEN_PATCH_ENV_NAMES`.
2. Target kind/name/namespace must match the failed resource.
3. Immutable fields or invalid strategic-merge content from the model.

**Actions:** Correct config/policy; apply manually from the suggested patch; keep `APPLY_MODE=manual` until patches look safe.

---

## Escalation

1. Collect operator + LLM logs and a redacted sample of the failing resource/events.
2. Open a GitHub issue referencing the matching runbook section.
3. For secret exposure, redact; rotate keys (OpenAI, webhooks) if needed.
