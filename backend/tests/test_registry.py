import unittest
from backend.agents.registry import AGENT_CATALOG,catalog_with_runtime
from backend.orchestrator import build_agents
class AgentRegistryTests(unittest.TestCase):
 def test_catalog_lifecycle(self):
  lifecycle={x["name"]:x["lifecycle"] for x in AGENT_CATALOG}
  self.assertEqual(lifecycle["market"],"managed")
  self.assertEqual(lifecycle["paid_work"],"dormant")
  self.assertEqual(lifecycle["microtask_executor"],"support")
 def test_merge_does_not_invent_runs(self):
  data=catalog_with_runtime([{"name":"market","enabled":1,"last_run":"2026-12-03T00:00:00+00:00","last_status":"ok","errors":0}])
  market=next(x for x in data if x["name"]=="market")
  paid=next(x for x in data if x["name"]=="paid_work")
  self.assertTrue(market["registered"]); self.assertEqual(market["last_status"],"ok")
  self.assertFalse(paid["registered"]); self.assertEqual(paid["last_status"],"mai registrato")
 def test_legacy_market_class_name_is_merged(self):
  data=catalog_with_runtime([{"name":"market","last_run":"2026-12-03T01:00:00+00:00"},{"name":"MarketResearchAgent","last_run":"2026-12-02T21:00:00+00:00"}])
  self.assertEqual(sum(x["name"]=="market" for x in data),1)
  self.assertNotIn("MarketResearchAgent",{x["name"] for x in data})
 def test_build_agents_match_managed_catalog(self):
  actual={getattr(x,"name","") for x in build_agents()}
  expected={x["name"] for x in AGENT_CATALOG if x["lifecycle"]=="managed"}
  self.assertEqual(actual,expected)
if __name__=="__main__": unittest.main()
