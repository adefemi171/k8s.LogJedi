"""POST /analyze endpoint; GET /analyses and /reports; POST /report-outcome for operator callback."""

import copy
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

import config
from models import AnalyzeRequest, AnalyzeResponse, ReportOutcomeRequest, UsageInfo
from services.analyzer import _build_prompt, analyze_workload

router = APIRouter()
logger = logging.getLogger(__name__)

# In-memory cap for request/response log (simple ring: last N chars)
_LOG_CAP = 8000
_log_buffer: list[str] = []

# Analyses: summary/result per request (for GET /analyses)
_MAX_ANALYSES = 100
_analyses: list[dict[str, Any]] = []

# Dedup cache: signature -> {"timestamp": float, "response": AnalyzeResponse}
_dedup_cache: dict[str, dict[str, Any]] = {}

# Reports: step-by-step log of what the LLM and operator did (for GET /reports)
_MAX_REPORTS = 100
_reports: list[dict[str, Any]] = []


def _redact_spec(spec: dict) -> dict:
    """Shallow redact for logging: truncate large spec."""
    if not spec:
        return {}
    s = json.dumps(spec)[:_LOG_CAP]
    return {"_truncated": len(json.dumps(spec)) > _LOG_CAP, "_preview": s[:500]}


def _get_containers_from_spec(spec: dict) -> list[Any]:
    """Get containers list from Pod spec or Deployment spec (spec.template.spec.containers)."""
    if not spec:
        return []
    # Pod: spec.containers
    c = spec.get("containers")
    if c:
        return c
    # Deployment/ReplicaSet: spec.spec.template.spec.containers or spec.template.spec.containers
    inner = spec.get("spec") or spec
    template = inner.get("template") or {}
    return template.get("spec", {}).get("containers") or []


def _describe_patch_step(req: AnalyzeRequest, resp: AnalyzeResponse) -> str:
    """Build a human-readable 'suggested patch' step from request spec and response action."""
    if not resp.action or not resp.action.patch:
        return "No patch suggested."
    spec = req.spec or {}
    patch = resp.action.patch or {}
    # Common case: image change in spec.containers
    patch_spec = patch.get("spec") or {}
    patch_containers = (
        patch_spec.get("containers") or (patch_spec.get("template") or {}).get("spec", {}).get("containers") or []
    )
    current_containers = _get_containers_from_spec(spec)
    current_by_name: dict[str, str] = {}
    for c in current_containers:
        if isinstance(c, dict) and c.get("name"):
            current_by_name[c["name"]] = str(c.get("image", ""))
    parts: list[str] = []
    for c in patch_containers:
        if not isinstance(c, dict):
            continue
        name = c.get("name", "")
        new_image = c.get("image")
        if new_image is None:
            continue
        old_image = current_by_name.get(name, "")
        if old_image and old_image != new_image:
            parts.append(f"container '{name}' image from {old_image} → {new_image}")
        else:
            parts.append(f"container '{name}' image set to {new_image}")
    if parts:
        return "Suggested patch: " + "; ".join(parts) + "."
    return "Suggested patch: " + json.dumps(patch)[:200] + ("..." if len(json.dumps(patch)) > 200 else ".")


def _build_report_steps(req: AnalyzeRequest, resp: AnalyzeResponse) -> list[dict[str, Any]]:
    """Build ordered steps for one analysis (LLM steps; operator step added later via POST /report-outcome)."""
    ts = datetime.now(timezone.utc).isoformat()
    steps: list[dict[str, Any]] = [
        {
            "step": 1,
            "timestamp": ts,
            "message": f"Received analysis request for {req.resource_kind} '{req.resource_name}' in namespace '{req.namespace}' (reason: {req.reason}).",
        },
        {"step": 2, "timestamp": ts, "message": f"Root cause: {resp.root_cause or '(none)'}"},
        {"step": 3, "timestamp": ts, "message": f"Recommendation: {resp.recommendation or '(none)'}"},
    ]
    if resp.action and resp.action.type == "k8s_patch":
        steps.append({"step": 4, "timestamp": ts, "message": _describe_patch_step(req, resp)})
    else:
        steps.append({"step": 4, "timestamp": ts, "message": "No k8s patch suggested (manual remediation only)."})
    return steps


def _store_analysis(req: AnalyzeRequest, resp: AnalyzeResponse) -> None:
    """Append one analysis record and one step-by-step report."""
    try:
        ts = datetime.now(timezone.utc).isoformat()
        record = {
            "analysis_id": resp.analysis_id,
            "timestamp": ts,
            "resource_kind": req.resource_kind,
            "resource_name": req.resource_name,
            "namespace": req.namespace,
            "reason": req.reason,
            "summary": resp.summary or "",
            "root_cause": resp.root_cause or "",
            "recommendation": resp.recommendation or "",
            "action": resp.action.model_dump() if resp.action else None,
            "usage": resp.usage.model_dump() if resp.usage else None,
        }
        _analyses.append(record)
        if len(_analyses) > _MAX_ANALYSES:
            _analyses.pop(0)

        report = {
            "analysis_id": resp.analysis_id,
            "timestamp": ts,
            "resource_kind": req.resource_kind,
            "resource_name": req.resource_name,
            "namespace": req.namespace,
            "reason": req.reason,
            "steps": _build_report_steps(req, resp),
        }
        _reports.append(report)
        if len(_reports) > _MAX_REPORTS:
            _reports.pop(0)
    except Exception as e:
        logger.warning("store analysis/report: %s", e)


def _log_request_response(req: AnalyzeRequest, resp: AnalyzeResponse) -> None:
    """Background task: store analysis and log request/response with sensitive fields redacted."""
    _store_analysis(req, resp)
    try:
        entry = {
            "request": {
                "resource_kind": req.resource_kind,
                "resource_name": req.resource_name,
                "namespace": req.namespace,
                "reason": req.reason,
                "events_count": len(req.events),
                "nodes_count": len(req.nodes or []),
                "spec": _redact_spec(req.spec),
                "recent_logs_lines": len(req.recent_logs or []),
                "historical_logs_lines": len(req.historical_logs or []),
            },
            "response": {
                "summary": (resp.summary or "")[:_LOG_CAP],
                "root_cause": (resp.root_cause or "")[:500],
                "recommendation": (resp.recommendation or "")[:500],
                "has_action": resp.action is not None,
                "usage": resp.usage.model_dump() if resp.usage else None,
            },
        }
        msg = json.dumps(entry)[:_LOG_CAP]
        _log_buffer.append(msg)
        if len(_log_buffer) > 100:
            _log_buffer.pop(0)
        logger.info("analyze request/response: %s", msg)
    except Exception as e:
        logger.warning("log request/response: %s", e)


def _failure_signature(req: AnalyzeRequest) -> str:
    """Compute a short signature for dedup checks."""
    first_messages = [e.message for e in (req.events or [])[:3]]
    messages_hash = hashlib.sha256("|".join(first_messages).encode("utf-8")).hexdigest()
    key = f"{req.resource_kind}/{req.namespace}/{req.resource_name}:{req.reason}:{messages_hash}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _response_chars(resp: AnalyzeResponse) -> int:
    """Approximate response chars used for usage accounting."""
    action_text = json.dumps(resp.action.model_dump()) if resp.action else ""
    return len(resp.summary or "") + len(resp.root_cause or "") + len(resp.recommendation or "") + len(action_text)


def _estimate_usage(prompt_chars: int, response_chars: int) -> UsageInfo:
    """Compute usage metadata from character counts."""
    estimated_tokens = (prompt_chars + response_chars + 3) // 4
    estimated_cost = (estimated_tokens / 1000.0) * config.COST_PER_1K_TOKENS
    return UsageInfo(
        prompt_chars=prompt_chars,
        response_chars=response_chars,
        estimated_tokens=estimated_tokens,
        estimated_cost_usd=round(estimated_cost, 8),
    )


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest) -> AnalyzeResponse:
    """Analyze a failed workload and return explanation and optional patch."""
    # Persist synchronously. BackgroundTasks can fail in constrained containers
    # with RuntimeError("can't start new thread"), leaving /analyses empty.
    if req.reason in config.SKIP_KNOWN_SIGNATURES:
        resp = AnalyzeResponse(
            summary=f"Skipped LLM analysis for known signature '{req.reason}'.",
            root_cause=f"Known failure signature: {req.reason}.",
            recommendation="Verify image name/tag and registry credentials, then ensure the registry is reachable from the cluster.",
            action=None,
        )
        resp.analysis_id = uuid.uuid4().hex
        resp.usage = _estimate_usage(0, _response_chars(resp))
        _log_request_response(req, resp)
        return resp

    signature = _failure_signature(req)
    now = time.time()
    cached = _dedup_cache.get(signature)
    if cached and (now - float(cached.get("timestamp", 0))) <= config.DEDUP_WINDOW_SECONDS:
        cached_resp = copy.deepcopy(cached["response"])
        if not cached_resp.summary.startswith("[deduplicated] "):
            cached_resp.summary = f"[deduplicated] {cached_resp.summary}"
        _log_request_response(req, cached_resp)
        return cached_resp

    prompt_chars = len(_build_prompt(req))
    resp = await analyze_workload(req)
    resp.analysis_id = uuid.uuid4().hex
    resp.usage = _estimate_usage(prompt_chars, _response_chars(resp))
    _dedup_cache[signature] = {"timestamp": now, "response": copy.deepcopy(resp)}
    _log_request_response(req, resp)
    return resp


@router.get("/analyses")
async def get_analyses(limit: int = 50) -> list[dict[str, Any]]:
    """Return the most recent analyses (summary, root cause, recommendation, action). Newest first."""
    n = min(max(1, limit), _MAX_ANALYSES)
    return list(reversed(_analyses[-n:]))


@router.get("/reports")
async def get_reports(limit: int = 50) -> list[dict[str, Any]]:
    """Return step-by-step reports: each report has 'steps' (received request, root cause, recommendation, suggested patch, and if applicable operator applied). Newest first."""
    n = min(max(1, limit), _MAX_REPORTS)
    return list(reversed(_reports[-n:]))


def _append_operator_step(report: dict[str, Any], body: ReportOutcomeRequest, ts: str) -> bool:
    """Append the operator step to a report unless it already has one."""
    steps = report.get("steps") or []
    if any("Operator applied" in str(s.get("message", "")) for s in steps):
        return False
    steps.append(
        {
            "step": len(steps) + 1,
            "timestamp": ts,
            "message": f"Operator applied patch to {body.resource_kind} '{body.resource_name}' in namespace '{body.namespace}'.",
        }
    )
    report["steps"] = steps
    return True


@router.post("/report-outcome")
async def report_outcome(body: ReportOutcomeRequest) -> dict[str, str]:
    """Called by the operator when it applies a patch. Appends an 'Operator applied patch' step to the matching report (by analysis_id when provided, else latest for the resource)."""
    ts = datetime.now(timezone.utc).isoformat()
    if body.analysis_id:
        for i in range(len(_reports) - 1, -1, -1):
            r = _reports[i]
            if r.get("analysis_id") == body.analysis_id:
                if _append_operator_step(r, body, ts):
                    logger.info("report-outcome: appended operator step for analysis %s", body.analysis_id)
                    return {"status": "ok", "message": "Appended operator step to report"}
    # Fall back to latest report for this resource that doesn't already have an operator step
    for i in range(len(_reports) - 1, -1, -1):
        r = _reports[i]
        if (
            r.get("resource_kind") == body.resource_kind
            and r.get("resource_name") == body.resource_name
            and r.get("namespace") == body.namespace
        ):
            if _append_operator_step(r, body, ts):
                logger.info(
                    "report-outcome: appended operator step for %s %s/%s",
                    body.resource_kind,
                    body.namespace,
                    body.resource_name,
                )
                return {"status": "ok", "message": "Appended operator step to report"}
    logger.warning(
        "report-outcome: no matching report for %s %s/%s", body.resource_kind, body.namespace, body.resource_name
    )
    return {"status": "not_found", "message": "No matching report found to append operator step"}
