#!/usr/bin/env python3
"""Unified structured log encoder, multiline stacktrace folder, and field-allowlist scrubber (P0-04)."""

from __future__ import annotations

import json
import re
import time
from typing import Any

# Low-cardinality Loki index labels ONLY (high-cardinality IDs stay in JSON body).
# In K8s multi-tenant production (native_multitenancy=True), tenant_id is moved out of stream
# labels into Loki's native X-Scope-OrgID partition header to avoid thousands-of-tenants stream explosion.
ALLOWED_LOKI_LABELS = frozenset({"service", "env", "level", "tenant_id"})
ALLOWED_LOKI_LABELS_NATIVE_MT = frozenset({"service", "env", "level"})

# Field allowlist for structured log records
ALLOWED_LOG_FIELDS = frozenset({
    "timestamp",
    "level",
    "service",
    "version",
    "env",
    "tenant_id",
    "error_code",
    "trace_id",
    "span_id",
    "request_id",
    "message",
    "duration_ms",
    "status",
    "source",
})

SECRET_PATTERNS = [
    re.compile(r"(?i)Authorization\s*[:=]\s*Bearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)Cookie\s*[:=]\s*[^\s\"';]+"),
    re.compile(r"(?i)postgres(?:ql)?://[^\s\"']+"),
    re.compile(r"(?i)X-Amz-Signature=[A-Za-z0-9]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
]

FORBIDDEN_FIELD_KEYS = frozenset({
    "authorization",
    "cookie",
    "dsn",
    "signed_url",
    "user_code",
    "source_code",
    "audio",
    "recording",
    "transcript",
    "prompt",
    "output",
    "password",
    "api_key",
})


def scrub_text(text: str) -> str:
    result = text
    for pat in SECRET_PATTERNS:
        result = pat.sub("[REDACTED]", result)
    return result


def fold_multiline(lines: list[str]) -> list[str]:
    """Merge indented / stacktrace continuation lines into the preceding log event."""
    folded: list[str] = []
    for raw in lines:
        if folded and (raw.startswith((" ", "\t", "Traceback", "  File ", "at ", "goroutine ")) or raw.lstrip().startswith("Caused by:")):
            folded[-1] = folded[-1] + "\\n" + raw.strip()
        else:
            folded.append(raw)
    return folded


def format_structured_log(
    record: dict[str, Any],
    transport: str = "otlp",
    native_multitenancy: bool = False,
) -> tuple[dict[str, str], str]:
    """Return (loki_labels, json_line) obeying single-source transport, allowlist, and scrubbing.

    transport must be either 'stdout' or 'otlp' (mutually exclusive to avoid duplicate ingestion).
    When native_multitenancy=True, tenant_id is excluded from Loki stream labels (use
    tenant_scope_headers() to set X-Scope-OrgID on the Loki/OTLP push request instead).
    """
    if transport not in ("stdout", "otlp"):
        raise ValueError("transport must be 'stdout' or 'otlp'")

    clean: dict[str, Any] = {
        "timestamp": record.get("timestamp") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": str(record.get("level") or "INFO").upper(),
        "service": str(record.get("service") or "unknown"),
        "version": str(record.get("version") or "0.1.4"),
        "env": str(record.get("env") or "local"),
        "tenant_id": str(record.get("tenant_id") or "tenant-default"),
        "error_code": str(record.get("error_code") or ""),
        "trace_id": str(record.get("trace_id") or ""),
        "span_id": str(record.get("span_id") or ""),
        "request_id": str(record.get("request_id") or ""),
        "source": transport,
    }
    for k, v in record.items():
        lk = k.lower()
        if lk in FORBIDDEN_FIELD_KEYS or k not in ALLOWED_LOG_FIELDS:
            continue
        if isinstance(v, str):
            clean[k] = scrub_text(v)
        else:
            clean[k] = v

    allowed = ALLOWED_LOKI_LABELS_NATIVE_MT if native_multitenancy else ALLOWED_LOKI_LABELS
    labels = {k: str(clean[k]) for k in allowed if clean.get(k)}
    return labels, json.dumps(clean, separators=(",", ":"), sort_keys=True)


def tenant_scope_headers(tenant_id: str) -> dict[str, str]:
    tid = str(tenant_id or "").strip()
    if not tid:
        raise ValueError("tenant_id is required for X-Scope-OrgID")
    return {"X-Scope-OrgID": tid}
