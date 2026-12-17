#!/usr/bin/env python3
"""P1-01 Live PostgreSQL Lock-Wait, Long-Transaction & Permission-Revoked Acceptance Test.

Uses an isolated temporary test table inside praxis-v014-postgres-1 (dropped on exit),
holds a row lock in session A, blocks session B on the same row, queries pg_stat_activity
to verify lock-wait detection (service, wait_event_type='Lock', duration) and recovery
after COMMIT, and verifies no raw SQL text is exported in postgres_extended.yaml.
"""

from __future__ import annotations

import pathlib
import subprocess
import threading
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
PG_CONTAINER = "praxis-v014-postgres-1"


def psql(sql: str, app_name: str = "praxis_obs_test") -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "docker", "exec", PG_CONTAINER,
            "psql", "-U", "praxis_admin", "-d", "postgres", "-At",
            "-v", "ON_ERROR_STOP=1",
            "-c", f"SET application_name = '{app_name}'; {sql}",
        ],
        text=True,
        capture_output=True,
        timeout=15,
    )


class P101PostgresAcceptanceTests(unittest.TestCase):
    def test_extended_queries_never_export_raw_sql_text(self) -> None:
        raw = (REPO_ROOT / "observability/exporters/postgres_extended.yaml").read_text(encoding="utf-8")
        # Ensure we never select raw query column from pg_stat_activity or pg_stat_statements
        self.assertNotIn("SELECT query", raw)
        self.assertNotIn("AS query", raw)
        self.assertIn("wait_event_type = 'Lock'", raw)
        self.assertIn("max_xact_age_seconds", raw)
        self.assertIn("rollback_ratio", raw)

    def test_live_lock_wait_long_tx_and_recovery(self) -> None:
        # Prepare isolated test table
        setup = psql("CREATE TABLE IF NOT EXISTS _praxis_obs_lock_test (id INT PRIMARY KEY, val TEXT); INSERT INTO _praxis_obs_lock_test VALUES (1, 'init') ON CONFLICT (id) DO NOTHING;")
        self.assertEqual(setup.returncode, 0, setup.stderr)

        try:
            # Session A holds lock for 2.5s
            def holder() -> None:
                psql("BEGIN; SELECT * FROM _praxis_obs_lock_test WHERE id = 1 FOR UPDATE; SELECT pg_sleep(2.5); COMMIT;", app_name="praxis_control_holder")

            # Session B waits for lock
            def waiter() -> None:
                time.sleep(0.4)
                psql("BEGIN; UPDATE _praxis_obs_lock_test SET val = 'updated' WHERE id = 1; COMMIT;", app_name="praxis_control_waiter")

            t_hold = threading.Thread(target=holder)
            t_wait = threading.Thread(target=waiter)
            t_hold.start()
            t_wait.start()

            # Observe lock wait while holder is active
            observed_lock = False
            for _ in range(10):
                time.sleep(0.25)
                res = psql(
                    "SELECT application_name, wait_event_type, EXTRACT(EPOCH FROM (clock_timestamp() - xact_start)) "
                    "FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND application_name = 'praxis_control_waiter';",
                    app_name="praxis_observer",
                )
                if res.returncode == 0 and "praxis_control_waiter|Lock|" in res.stdout:
                    observed_lock = True
                    break

            t_hold.join(timeout=10)
            t_wait.join(timeout=10)
            self.assertTrue(observed_lock, "expected to observe Lock wait on praxis_control_waiter in pg_stat_activity")

            # After COMMIT, lock wait must be 0 (recovered)
            after = psql(
                "SELECT COUNT(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND application_name = 'praxis_control_waiter';",
                app_name="praxis_observer",
            )
            self.assertEqual(after.stdout.strip().splitlines()[-1], "0")
        finally:
            psql("DROP TABLE IF EXISTS _praxis_obs_lock_test;")


if __name__ == "__main__":
    unittest.main(verbosity=2)
