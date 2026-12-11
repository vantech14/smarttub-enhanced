"""Freshness uses operational response evidence, never a synthetic heartbeat."""

from datetime import UTC, datetime, timedelta
from unittest import TestCase

from custom_components.smarttub_enhanced.api import SpaStateFull
from custom_components.smarttub_enhanced.freshness import STALE_SECONDS, Freshness


class FreshnessTests(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 11, 22, 23, tzinfo=UTC)
        self.old = self.now - timedelta(hours=4)
        self.water = self.old - timedelta(minutes=37)
        self.snapshot = {
            "lastUpdated": self.old.isoformat(),
            "water": {"temperatureLastUpdated": self.water.isoformat()},
            "online": True,
            "signal": {"updateAt": self.now.isoformat()},
            "fieldsLastUpdated": {"online": self.old.isoformat()},
        }
        self.health = Freshness()

    def test_fresh_and_slow_water_reporting(self):
        self.snapshot["lastUpdated"] = self.now.isoformat()
        self.health.observe(self.snapshot, self.now)
        self.assertIs(self.health.stale, False)
        self.assertEqual(self.health.water_at, self.water)
        self.assertEqual(self.health.age(self.now + timedelta(minutes=2)), 120)
        self.assertEqual(self.health.attributes()["physical_connectivity"], "unknown")
        self.assertEqual(self.health.diagnostics()["signal_updated"], self.now.isoformat())

    def test_long_idle_without_command_or_heartbeat(self):
        for i in range(720):
            self.health.observe(self.snapshot, self.now + timedelta(minutes=i))
        self.assertEqual(self.health.unchanged, 719)
        self.assertIsNone(self.health.stale)
        self.assertFalse(self.health.pause_learning)
        self.assertEqual(self.health.reason, "old_status_may_be_idle")
        self.assertEqual(self.health.attributes()["stale_threshold_seconds"], STALE_SECONDS)

    def test_repeated_old_data_after_command_loss_outage_and_recovery(self):
        failure = self.now - timedelta(minutes=2)
        self.health.observe(self.snapshot, self.now, failure)
        self.assertIsNone(self.health.stale)
        self.health.observe(self.snapshot, self.now + timedelta(minutes=1), failure)
        self.assertTrue(self.health.stale)
        self.assertTrue(self.health.pause_learning)
        self.health.observe(self.snapshot, self.now + timedelta(hours=2))
        self.assertTrue(self.health.stale)
        self.health.unavailable()
        self.assertIsNone(self.health.stale)
        self.assertEqual(self.health.status_at, self.old)
        self.health.observe(self.snapshot, self.now + timedelta(hours=3))
        self.assertTrue(self.health.stale)
        fresh = self.now + timedelta(hours=4)
        self.snapshot["lastUpdated"] = fresh.isoformat()
        self.health.observe(self.snapshot, fresh)
        self.assertIs(self.health.stale, False)
        self.assertEqual(self.health.unchanged, 0)
        self.assertEqual(
            [t["to"] for t in self.health.transitions],
            ["suspected_stale", "unknown", "suspected_stale", "fresh"],
        )

    def test_outage_breaks_unchanged_count_without_erasing_timestamp(self):
        self.health.observe(self.snapshot, self.now)
        self.health.unavailable()
        self.assertEqual(self.health.status_at, self.old)
        self.health.observe(self.snapshot, self.now + timedelta(minutes=2), self.now)
        self.assertEqual(self.health.unchanged, 0)
        self.assertIsNone(self.health.stale)
        self.health.observe(self.snapshot, self.now + timedelta(minutes=3), self.now)
        self.assertTrue(self.health.stale)

    def test_older_unconfirmed_write_does_not_trigger(self):
        for i in range(2):
            self.health.observe(self.snapshot, self.now + timedelta(minutes=i), self.old)
        self.assertIsNone(self.health.stale)

    def test_threshold_offline_and_restart(self):
        self.snapshot["online"] = False
        self.health.observe(self.snapshot, self.old + timedelta(seconds=STALE_SECONDS - 1))
        self.assertFalse(self.health.stale)
        self.health.observe(self.snapshot, self.old + timedelta(seconds=STALE_SECONDS))
        self.assertTrue(self.health.stale)
        restarted = Freshness()
        restarted.observe(self.snapshot, self.now)
        self.assertIsNone(restarted.stale)
        self.assertEqual(restarted.unchanged, 0)

    def test_invalid_times_do_not_break_payload_parsing(self):
        for raw in (
            None,
            123,
            "bad",
            "2026-12-10T18:01:00",
            "0001-01-01T00:00:00+10:00",
            (self.now + timedelta(minutes=5)).isoformat(),
        ):
            state = SpaStateFull(
                None,
                {
                    "lastUpdated": raw,
                    "fieldsLastUpdated": {"heater": "malformed"},
                    "water": {"temperatureLastUpdated": "malformed"},
                },
            )
            self.health.observe(state.properties, self.now)
            self.assertIsNone(self.health.stale)
            self.assertIsNone(self.health.status_at)
            self.assertIsNone(self.health.age(self.now))
        self.health.observe({}, self.now)
        self.assertIsNone(self.health.stale)

    def test_conflicting_times_are_indeterminate(self):
        self.snapshot["online"] = False
        self.snapshot["fieldsLastUpdated"]["heater"] = self.now.isoformat()
        for _ in range(2):
            self.health.observe(self.snapshot, self.now)
        self.assertIsNone(self.health.stale)
        self.assertTrue(self.health.pause_learning)
        self.assertEqual(self.health.reason, "inconsistent_timestamps")

    def test_repeated_rollback_and_bounded_transitions(self):
        fresh = {"lastUpdated": self.now.isoformat()}
        for _ in range(15):
            self.health.observe(fresh, self.now)
            self.health.observe(self.snapshot, self.now)
            self.assertIsNone(self.health.stale)
            self.health.observe(self.snapshot, self.now)
            self.assertTrue(self.health.stale)
        self.assertEqual(len(self.health.transitions), 20)
