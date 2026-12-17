#!/usr/bin/env python3
"""Unit tests for edge_events.py W3C traceparent validation and allowlist log encoding."""

import json
import unittest
import uuid

from edge_events import encode, parse_traceparent


class EdgeEventsTests(unittest.TestCase):
    def test_valid_traceparent_preserved_without_duplicate_root(self) -> None:
        tid = "4bf92f3577b34da6a3ce929d0e0e4736"
        pid = "00f067aa0ba902b7"
        event = {
            "service_name": "praxis-control",
            "request_method": "POST",
            "status": 200,
            "request_id": str(uuid.uuid4()),
            "traceparent": f"00-{tid}-{pid}-01",
            "ts": 1797500000.5,
            "duration": 0.123,
            "tenant_id": "tenant-a",
            "authorization": "Bearer MUST_NOT_APPEAR",
            "cookie": "session=MUST_NOT_APPEAR",
        }
        out = encode(event)
        span = out["traces"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertEqual(span["traceId"], tid)
        self.assertEqual(span["parentSpanId"], pid)
        raw_log = out["logs"]["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]["body"]["stringValue"]
        self.assertNotIn("MUST_NOT_APPEAR", raw_log)
        parsed = json.loads(raw_log)
        self.assertEqual(parsed["trace_id"], tid)
        self.assertEqual(parsed["tenant_id"], "tenant-a")
        self.assertEqual(parsed["service"], "praxis-control")

    def test_invalid_traceparent_rejected_and_falls_back_to_request_id(self) -> None:
        self.assertEqual(parse_traceparent("00-" + "0" * 32 + "-00f067aa0ba902b7-01"), (None, None))
        self.assertEqual(parse_traceparent("garbage-header"), (None, None))
        req_id = str(uuid.uuid4())
        event = {
            "service_name": "praxis-llm-gateway",
            "request_method": "POST",
            "status": 502,
            "request_id": req_id,
            "traceparent": "invalid-external-header",
            "ts": 1797500001.0,
            "duration": 0.5,
        }
        out = encode(event)
        span = out["traces"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
        self.assertEqual(span["traceId"], uuid.UUID(req_id).hex)
        self.assertNotIn("parentSpanId", span)
        self.assertEqual(span["status"]["code"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
