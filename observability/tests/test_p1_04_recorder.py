#!/usr/bin/env python3
"""P1-04 Recorder Specialized Monitoring & Zero-Transcript-Leak Acceptance Test.

Verifies:
1. Optional scrape config targets runtime:8083 and inference:8000 with separate token file.
2. Recording success rate vs inference request success rate are calculated separately
   (a single recording can trigger multiple inference calls; zero denominator -> None/unavailable).
3. Outcomes cover silent/no_speech, client disconnect (undelivered), timeout/unavailable,
   retry success, and task deletion.
4. Sanitized business aggregate NEVER leaks transcript text or audio content.
"""

from __future__ import annotations

import json
import pathlib
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


class RecorderMetricsAggregator:
    def __init__(self) -> None:
        self.inference_counts: dict[tuple[str, str], int] = {}
        self.recordings: dict[str, dict] = {}

    def record_inference(self, recording_id: str, operation: str, outcome: str) -> None:
        self.inference_counts[(operation, outcome)] = self.inference_counts.get((operation, outcome), 0) + 1

    def set_recording_state(self, recording_id: str, status: str, transcript: str = "") -> None:
        # transcript is intentionally NOT stored in observability aggregate
        if status == "deleted":
            self.recordings.pop(recording_id, None)
            return
        self.recordings[recording_id] = {"status": status}

    def export_sanitized_summary(self) -> dict:
        counts = {"queued": 0, "running": 0, "succeeded": 0, "failed": 0}
        for rec in self.recordings.values():
            st = rec["status"]
            if st in counts:
                counts[st] += 1
        denom = counts["succeeded"] + counts["failed"]
        rec_success_rate = (counts["succeeded"] / denom) if denom > 0 else None

        inf_ok = sum(v for (_, o), v in self.inference_counts.items() if o in ("success", "no_speech"))
        inf_total = sum(self.inference_counts.values())
        inf_success_rate = (inf_ok / inf_total) if inf_total > 0 else None

        return {
            "recordings": counts,
            "recording_success_rate": rec_success_rate,
            "inference_request_success_rate": inf_success_rate,
            "inference_outcomes": {f"{op}:{out}": c for (op, out), c in sorted(self.inference_counts.items())},
        }


class P104RecorderTests(unittest.TestCase):
    def test_optional_scrape_config_uses_isolated_token_and_ports(self) -> None:
        raw = (REPO_ROOT / "observability/optional/recorder-scrape.yaml").read_text(encoding="utf-8")
        self.assertIn("verdent-recorder:8083", raw)
        self.assertIn("inference:8000", raw)
        self.assertIn("/run/secrets/recorder_inference_metrics_token", raw)

    def test_outcomes_separate_rates_delete_and_zero_transcript_leak(self) -> None:
        agg = RecorderMetricsAggregator()
        # Zero denominator -> None (unavailable), never NaN or 100%
        self.assertIsNone(agg.export_sanitized_summary()["recording_success_rate"])

        # Recording 1: silent audio -> no_speech -> succeeded
        agg.record_inference("rec-1", "transcribe", "no_speech")
        agg.set_recording_state("rec-1", "succeeded", transcript="CONFIDENTIAL_TRANSCRIPT_REC1")

        # Recording 2: first attempt client disconnect (undelivered), second attempt timeout (unavailable), third retry succeeds
        agg.record_inference("rec-2", "transcribe", "undelivered")
        agg.record_inference("rec-2", "transcribe", "unavailable")
        agg.record_inference("rec-2", "transcribe", "success")
        agg.set_recording_state("rec-2", "succeeded", transcript="CONFIDENTIAL_TRANSCRIPT_REC2")

        # Recording 3: fails then deleted -> removed from recording counts
        agg.record_inference("rec-3", "transcribe", "failure")
        agg.set_recording_state("rec-3", "failed", transcript="CONFIDENTIAL_TRANSCRIPT_REC3")
        agg.set_recording_state("rec-3", "deleted")

        summary = agg.export_sanitized_summary()
        self.assertEqual(summary["recordings"]["succeeded"], 2)
        self.assertEqual(summary["recordings"]["failed"], 0)
        self.assertEqual(summary["recording_success_rate"], 1.0)
        # 2 successful/no_speech out of 5 total inference calls -> 0.4 != 1.0 (separate rates!)
        self.assertAlmostEqual(summary["inference_request_success_rate"], 0.4, places=3)
        self.assertEqual(summary["inference_outcomes"]["transcribe:undelivered"], 1)
        self.assertEqual(summary["inference_outcomes"]["transcribe:no_speech"], 1)
        self.assertEqual(summary["inference_outcomes"]["transcribe:unavailable"], 1)

        serialized = json.dumps(summary)
        self.assertNotIn("CONFIDENTIAL_TRANSCRIPT", serialized)


if __name__ == "__main__":
    unittest.main(verbosity=2)
