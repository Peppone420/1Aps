import unittest
from datetime import datetime, timezone
from backend.coordinator import is_due, plan_cycle


class FakeAgent:
    def __init__(self, name, interval_min=0):
        self.name = name
        self.interval_min = interval_min


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

    def test_interval_zero_runs_every_cycle(self):
        self.assertTrue(is_due("2026-12-03T11:59:59+00:00", 0, self.now))

    def test_interval_respected(self):
        self.assertFalse(is_due("2026-12-03T11:30:00+00:00", 60, self.now))
        self.assertTrue(is_due("2026-12-03T10:59:59+00:00", 60, self.now))

    def test_invalid_or_missing_history_is_due(self):
        self.assertTrue(is_due(None, 60, self.now))
        self.assertTrue(is_due("not-a-date", 60, self.now))

    def test_security_and_revenue_priority(self):
        agents = [FakeAgent("automation", 60), FakeAgent("market", 1440),
                  FakeAgent("microtasks", 60), FakeAgent("security", 0)]
        plan = plan_cycle(agents, [], now=self.now)
        self.assertEqual([x["name"] for x in plan["selected"]],
                         ["security", "microtasks", "market", "automation"])

    def test_disabled_and_not_due_are_skipped(self):
        agents = [FakeAgent("market", 60), FakeAgent("automation", 60)]
        rows = [
            {"name": "market", "enabled": 1, "last_run": "2026-12-03T11:30:00+00:00"},
            {"name": "automation", "enabled": 0, "last_run": None},
        ]
        plan = plan_cycle(agents, rows, now=self.now)
        self.assertEqual(plan["selected"], [])
        self.assertEqual({x["reason"] for x in plan["skipped"]},
                         {"intervallo non scaduto", "disabilitato"})

    def test_cap_defers_without_marking_agent_as_run(self):
        agents = [FakeAgent("security"), FakeAgent("microtasks"), FakeAgent("market")]
        plan = plan_cycle(agents, [], now=self.now, max_agents=2)
        self.assertEqual([x["name"] for x in plan["selected"]], ["security", "microtasks"])
        self.assertEqual(plan["skipped"][0]["decision"], "defer")
        self.assertEqual(plan["skipped"][0]["name"], "market")

    def test_force_overrides_interval(self):
        agent = FakeAgent("market", 1440)
        rows = [{"name": "market", "enabled": 1, "last_run": "2026-12-03T11:59:00+00:00"}]
        plan = plan_cycle([agent], rows, now=self.now, forced_names={"market"})
        self.assertEqual(plan["selected"][0]["reason"], "forzato")

    def test_support_agents_are_not_injected(self):
        managed = {"market", "microtasks", "basketball", "strategy", "automation", "financial", "security"}
        agents = [FakeAgent(name) for name in sorted(managed)]
        plan = plan_cycle(agents, [], now=self.now)
        self.assertNotIn("microtask_executor", {x["name"] for x in plan["selected"]})
        self.assertNotIn("paid_work", {x["name"] for x in plan["selected"]})


if __name__ == "__main__":
    unittest.main()
