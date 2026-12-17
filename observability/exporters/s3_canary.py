#!/usr/bin/env python3
"""Isolated-Prefix Object Storage (S3/MinIO) Integrity Canary (P1-03).

Periodically:
1. Writes a random small object under an isolated canary prefix (`_praxis-obs-canary/`).
2. Reads it back and verifies SHA-256 checksum.
3. Deletes the canary object and tracks residual object count.

Distinguishes:
- deny_write / write_failed
- deny_read / read_failed / checksum_mismatch
- deny_delete / delete_failed
- canary_stopped (stale last_success_timestamp_seconds)
Never touches real customer objects; never assumes infinite capacity when external S3
omits capacity metrics.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Protocol


class ObjectStoreBackend(Protocol):
    def put_object(self, key: str, data: bytes) -> None: ...
    def get_object(self, key: str) -> bytes: ...
    def delete_object(self, key: str) -> None: ...
    def list_prefix(self, prefix: str) -> list[str]: ...
    def capacity_bytes(self) -> tuple[int, int] | None: ...  # (total, free) or None if unavailable


@dataclass
class CanaryResult:
    ok: bool
    failed_stage: str = ""
    failure_code: str = ""
    stage_durations: dict[str, float] = field(default_factory=dict)
    residual_objects: int = 0
    capacity_known: bool = False
    capacity_total_bytes: int = 0
    capacity_free_bytes: int = 0
    last_success_ts: float = 0.0


class S3Canary:
    def __init__(self, backend: ObjectStoreBackend, prefix: str = "_praxis-obs-canary/") -> None:
        if not prefix.endswith("/") or not prefix.startswith("_"):
            raise ValueError("canary prefix must be isolated (e.g. _praxis-obs-canary/)")
        self.backend = backend
        self.prefix = prefix
        self.last_success_ts: float = 0.0
        self.failure_counts: dict[tuple[str, str], int] = {}

    def run_once(self) -> CanaryResult:
        res = CanaryResult(ok=False, last_success_ts=self.last_success_ts)
        cap = self.backend.capacity_bytes()
        if cap is not None:
            res.capacity_known = True
            res.capacity_total_bytes, res.capacity_free_bytes = cap

        payload = secrets.token_bytes(256)
        expected_hash = hashlib.sha256(payload).hexdigest()
        key = f"{self.prefix}probe-{int(time.time() * 1000)}-{secrets.token_hex(4)}.bin"

        # Stage 1: Write
        t0 = time.monotonic()
        try:
            self.backend.put_object(key, payload)
        except PermissionError:
            return self._fail(res, "write", "deny_write", t0)
        except Exception:
            return self._fail(res, "write", "write_failed", t0)
        res.stage_durations["write"] = time.monotonic() - t0

        # Stage 2: Read + Verify
        t1 = time.monotonic()
        try:
            got = self.backend.get_object(key)
        except PermissionError:
            self._best_effort_cleanup(key)
            return self._fail(res, "read", "deny_read", t1)
        except Exception:
            self._best_effort_cleanup(key)
            return self._fail(res, "read", "read_failed", t1)
        res.stage_durations["read"] = time.monotonic() - t1

        if hashlib.sha256(got).hexdigest() != expected_hash:
            self._best_effort_cleanup(key)
            return self._fail(res, "verify", "checksum_mismatch", t1)

        # Stage 3: Delete
        t2 = time.monotonic()
        try:
            self.backend.delete_object(key)
        except PermissionError:
            res.residual_objects = self._count_residuals()
            return self._fail(res, "delete", "deny_delete", t2)
        except Exception:
            res.residual_objects = self._count_residuals()
            return self._fail(res, "delete", "delete_failed", t2)
        res.stage_durations["delete"] = time.monotonic() - t2

        res.residual_objects = self._count_residuals()
        self.last_success_ts = time.time()
        res.last_success_ts = self.last_success_ts
        res.ok = True
        return res

    def _fail(self, res: CanaryResult, stage: str, code: str, started: float) -> CanaryResult:
        res.stage_durations[stage] = time.monotonic() - started
        res.failed_stage = stage
        res.failure_code = code
        self.failure_counts[(stage, code)] = self.failure_counts.get((stage, code), 0) + 1
        return res

    def _best_effort_cleanup(self, key: str) -> None:
        try:
            self.backend.delete_object(key)
        except Exception:
            pass

    def _count_residuals(self) -> int:
        try:
            return len(self.backend.list_prefix(self.prefix))
        except Exception:
            return -1

    def render_prometheus(self, last_result: CanaryResult) -> str:
        lines = [
            "# HELP praxis_s3_canary_up Whether the last S3 canary probe succeeded (1=ok, 0=failed)",
            "# TYPE praxis_s3_canary_up gauge",
            f"praxis_s3_canary_up {1 if last_result.ok else 0}",
            "# HELP praxis_s3_canary_last_success_timestamp_seconds Unix timestamp of last successful canary",
            "# TYPE praxis_s3_canary_last_success_timestamp_seconds gauge",
            f"praxis_s3_canary_last_success_timestamp_seconds {self.last_success_ts:.3f}",
            "# HELP praxis_s3_canary_residual_objects Residual canary objects remaining under isolated prefix",
            "# TYPE praxis_s3_canary_residual_objects gauge",
            f"praxis_s3_canary_residual_objects {last_result.residual_objects}",
            "# HELP praxis_s3_capacity_known Whether storage capacity metrics are available (0=unavailable, never infinite)",
            "# TYPE praxis_s3_capacity_known gauge",
            f"praxis_s3_capacity_known {1 if last_result.capacity_known else 0}",
        ]
        for stage, dur in sorted(last_result.stage_durations.items()):
            lines.append(f'praxis_s3_canary_stage_duration_seconds{{stage="{stage}"}} {dur:.6f}')
        for (stage, code), cnt in sorted(self.failure_counts.items()):
            lines.append(f'praxis_s3_canary_failure_total{{stage="{stage}",code="{code}"}} {cnt}')
        return "\n".join(lines) + "\n"
