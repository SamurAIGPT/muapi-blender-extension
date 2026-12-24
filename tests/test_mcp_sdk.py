"""Interoperability check against the official MCP Python Streamable HTTP client."""
import asyncio
import json
import threading
import unittest

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from core.mcp import LocalMCPServer


class FakeManager:
    def __init__(self):
        self.approved = []
        self.quote_requests = 0

    def _mcp_scene(self):
        return {"scene": "SDK Scene"}

    def _mcp_jobs(self):
        return []

    def _mcp_models(self, lane):
        return {"lane": lane, "models": []}

    def _mcp_quote(self):
        self.quote_requests += 1
        return {"status": "estimating"}

    def _mcp_get_quote(self):
        return {"status": "ready", "quote_id": "sdk-quote"}

    def _mcp_approve(self, token):
        self.approved.append(token)
        return {"status": "submitted", "quote_id": token}


class MCPSDKTests(unittest.TestCase):
    def test_official_client_lifecycle_tools_and_explicit_approval(self):
        manager = FakeManager()
        server = LocalMCPServer(manager, 0, "sdk-test-token-" + "x" * 40)
        stop = threading.Event()

        def pump_blender_main_thread():
            while not stop.is_set():
                if not server.dispatch_one():
                    stop.wait(0.005)

        pump = threading.Thread(target=pump_blender_main_thread, daemon=True)
        pump.start()

        async def interact():
            async with httpx.AsyncClient(headers={
                    "Authorization": "Bearer " + server.token}, timeout=5) as http_client:
                async with streamable_http_client(server.address, http_client=http_client) as (
                        read_stream, write_stream, _):
                    async with ClientSession(read_stream, write_stream) as session:
                        initialized = await session.initialize()
                        tools = await session.list_tools()
                        scene = await session.call_tool("inspect_scene", {})
                        quote_started = await session.call_tool("quote_current_generation", {})
                        quote = await session.call_tool("get_generation_quote", {})
                        denied = await session.call_tool("approve_generation", {"quote_id": "sdk-quote"})
                        approved = await session.call_tool("approve_generation", {
                            "quote_id": "sdk-quote", "approval": "APPROVE"})
                        return initialized, tools, scene, quote_started, quote, denied, approved

        try:
            initialized, tools, scene, quote_started, quote, denied, approved = asyncio.run(interact())
        finally:
            stop.set()
            pump.join(2)
            server.close()

        self.assertEqual(initialized.protocolVersion, "2025-03-26")
        self.assertIn("inspect_scene", {tool.name for tool in tools.tools})
        self.assertFalse(scene.isError)
        self.assertEqual(json.loads(scene.content[0].text)["scene"], "SDK Scene")
        self.assertFalse(quote_started.isError)
        self.assertEqual(json.loads(quote.content[0].text)["quote_id"], "sdk-quote")
        self.assertTrue(denied.isError)
        self.assertFalse(approved.isError)
        self.assertEqual(manager.quote_requests, 1)
        self.assertEqual(manager.approved, ["sdk-quote"])


if __name__ == "__main__":
    unittest.main()
