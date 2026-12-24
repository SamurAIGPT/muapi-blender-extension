import json
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from core.mcp import LocalMCPServer


class FakeManager:
    def _mcp_scene(self):
        return {"scene": "Scene"}

    def _mcp_jobs(self):
        return []

    def _mcp_models(self, lane):
        return {"lane": lane, "models": []}

    def _mcp_quote(self):
        return {"status": "estimating"}

    def _mcp_get_quote(self):
        return {"status": "ready", "quote_id": "q"}

    def _mcp_approve(self, token):
        return {"status": "submitted", "quote_id": token}


class MCPTests(unittest.TestCase):
    def setUp(self):
        self.server = LocalMCPServer(FakeManager(), 0, "test-token-" + "x" * 40)

    def tearDown(self):
        self.server.close()

    def request(self, payload, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        request = Request(self.server.address, data=json.dumps(payload).encode(), headers=headers)
        failure = None
        for _ in range(3):
            try:
                return urlopen(request, timeout=2)
            except ConnectionAbortedError as error:
                failure = error
                time.sleep(0.05)
        raise failure

    def test_rejects_unauthorized_http_before_queueing(self):
        with self.assertRaises(HTTPError) as error:
            self.request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(error.exception.code, 401)
        self.assertTrue(self.server.requests.empty())

    def test_authorized_requests_are_dispatched_on_caller_thread(self):
        output = {}

        def call():
            with self.request({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                               "params": {"name": "inspect_scene"}}, self.server.token) as response:
                output.update(json.load(response))

        worker = threading.Thread(target=call)
        worker.start()
        for _ in range(100):
            if self.server.dispatch_one():
                break
            worker.join(0.01)
        worker.join(2)
        self.assertFalse(worker.is_alive())
        value = json.loads(output["result"]["content"][0]["text"])
        self.assertEqual(value, {"scene": "Scene"})

    def test_generation_requires_explicit_approval(self):
        with self.assertRaisesRegex(ValueError, "Explicit approval"):
            self.server._tool("approve_generation", {"quote_id": "q"})
        self.assertEqual(self.server._tool("approve_generation", {
            "quote_id": "q", "approval": "APPROVE"}), {"status": "submitted", "quote_id": "q"})


if __name__ == "__main__":
    unittest.main()
