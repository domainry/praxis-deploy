#!/usr/bin/env python3
"""P0-04 Structured Logging, Allowlist Scrubbing, Multiline Folding & Label Cardinality Tests."""

import json
import unittest

from structured_log import ALLOWED_LOKI_LABELS, fold_multiline, format_structured_log


class P004LoggingTests(unittest.TestCase):
    def test_allowlist_and_secret_scrubbing_zero_hits(self) -> None:
        raw = {
            "level": "error",
            "service": "praxis-recorder",
            "version": "0.1.4",
            "env": "prod",
            "tenant_id": "tenant-a",
            "error_code": "upstream_502",
            "trace_id": "11111111111111111111111111111111",
            "span_id": "aaaa1111aaaa1111",
            "request_id": "req-high-card-999999",
            "message": "failed Authorization: Bearer SUPERSECRETJWT Cookie: sid=xyz123 dsn=postgres://u:p@db/app https://s3/x?X-Amz-Signature=deadbeef sk-live-987654321",
            "authorization": "Bearer MUST_BE_DROPPED",
            "cookie": "sid=MUST_BE_DROPPED",
            "dsn": "postgres://root:pw@pg/db",
            "signed_url": "https://s3/file?X-Amz-Signature=abcd",
            "user_code": "def secret(): return 42",
            "transcript": "CONFIDENTIAL MEETING TRANSCRIPT TEXT",
        }
        labels, line = format_structured_log(raw, transport="otlp")
        # High-cardinality IDs must NOT be Loki index labels
        self.assertEqual(set(labels.keys()), ALLOWED_LOKI_LABELS)
        for hc in ("trace_id", "span_id", "request_id", "user_id"):
            self.assertNotIn(hc, labels)

        # Zero secret / sensitive body hits in stored JSON line
        for secret in (
            "SUPERSECRETJWT",
            "xyz123",
            "postgres://u:p@db/app",
            "deadbeef",
            "sk-live-987654321",
            "MUST_BE_DROPPED",
            "def secret()",
            "CONFIDENTIAL MEETING TRANSCRIPT TEXT",
        ):
            self.assertNotIn(secret, line)

        parsed = json.loads(line)
        self.assertEqual(parsed["trace_id"], "11111111111111111111111111111111")
        self.assertEqual(parsed["request_id"], "req-high-card-999999")
        self.assertEqual(parsed["source"], "otlp")

    def test_multiline_exception_folding(self) -> None:
        lines = [
            "ERROR request failed",
            "  File \"/app/main.py\", line 42, in handle",
            "    raise RuntimeError('boom')",
            "INFO next request ok",
        ]
        folded = fold_multiline(lines)
        self.assertEqual(len(folded), 2)
        self.assertIn("RuntimeError('boom')", folded[0])
        self.assertEqual(folded[1], "INFO next request ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
