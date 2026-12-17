"""Integration tests against an installed server in a separate process."""

import importlib.util
import sys
import unittest


@unittest.skipUnless(
    importlib.util.find_spec("mcp"), "Install .[mcp] to run stdio tests"
)
class Stdio(unittest.IsolatedAsyncioTestCase):
    async def connected(self, check):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=["-I", "-m", "homebrain_mcp"]
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            self.client = client
            await client.initialize()
            await check()

    async def test_protocol(self):
        await self.connected(self.check_protocol)

    async def test_validation(self):
        await self.connected(self.check_validation)

    async def invoke(self, name, **args):
        r = await self.client.call_tool("homebrain_" + name, args)
        self.assertFalse(r.isError, r.content)
        return r.structuredContent

    async def check_protocol(self):
        tools = (await self.client.list_tools()).tools
        self.assertEqual(len(tools), 8)
        self.assertTrue(
            all(
                t.annotations.readOnlyHint and not t.annotations.openWorldHint
                for t in tools
            )
        )
        status = await self.invoke("get_status")
        self.assertEqual(status["version"], "0.2.0")
        self.assertFalse(status["device_access"])
        f = await self.invoke("simulate_scenario", scenario={})
        self.assertEqual(f["forecast"]["start"], "05:30")
        p = await self.invoke("predict_comfort", scenario={})
        self.assertEqual(p["selected"]["wake_c"], 20.29)
        c = await self.invoke("compare_schedules", scenario={})
        self.assertEqual(len(c["candidates"]), 4)
        self.assertEqual(c["candidates"][2]["delta_wake_c"], 1.95)
        e = await self.invoke("explain_decision", scenario={"indoor_c": 12})
        self.assertFalse(e["target_reachable"])
        r = await self.invoke("get_recommendations", scenario={"indoor_c": 12})
        self.assertIsNone(r["baseline_start"])
        preview = await self.invoke("preview_intention", scenario={}, new_wake="06:30")
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["after"]["wake"], "06:30")
        self.assertEqual(p, await self.invoke("predict_comfort", scenario={}))
        acc = await self.invoke(
            "evaluate_accuracy",
            samples=[
                {"observed_c": 19, "predicted_c": 20},
                {"observed_c": 21, "predicted_c": 20},
            ],
        )
        self.assertEqual(acc, {"count": 2, "bias_c": 0, "mae_c": 1, "rmse_c": 1})

    async def check_validation(self):
        for scenario in [
            {"wake": "04:59"},
            {"scheduled_start": "06:15"},
            {"target_c": 15},
            {"indoor_c": 90},
            {"unknown": 1},
        ]:
            r = await self.client.call_tool(
                "homebrain_simulate_scenario", {"scenario": scenario}
            )
            self.assertTrue(r.isError, scenario)
        r = await self.client.call_tool("homebrain_evaluate_accuracy", {"samples": []})
        self.assertTrue(r.isError)
        for t in ["05:00", "11:40"]:
            result = await self.invoke("predict_comfort", scenario={"wake": t})
            self.assertEqual(result["wake"], t)
