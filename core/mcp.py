"""Token-protected, loopback MCP HTTP bridge into Blender's main thread."""
import hmac
import http.server
import json
import queue
import threading


MAX_BODY = 64 * 1024
PROTOCOL_VERSION = "2025-03-26"


class LocalMCPServer:
    def __init__(self, manager, port, token):
        if not token or len(token) < 32:
            raise ValueError("Set a local MCP token with at least 32 characters")
        self.manager = manager
        self.token = token
        self.requests = queue.Queue()
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _format, *_args):
                return

            def _send(self, status, value):
                data = json.dumps(value, separators=(",", ":")).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
                self.wfile.flush()
                self.close_connection = True

            def do_POST(self):
                if self.path != "/mcp":
                    self._send(404, {"error": "not found"})
                    return
                authorization = self.headers.get("Authorization", "")
                if not hmac.compare_digest(authorization, "Bearer " + bridge.token):
                    self._send(401, {"error": "unauthorized"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0 or length > MAX_BODY:
                        raise ValueError("invalid request size")
                    request = json.loads(self.rfile.read(length))
                    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                        raise ValueError("invalid JSON-RPC request")
                except (ValueError, TypeError, json.JSONDecodeError):
                    self._send(400, {"error": "invalid request"})
                    return
                if "id" not in request:
                    self._send(202, {})
                    return
                completed = threading.Event()
                result = {}
                bridge.requests.put((request, completed, result))
                if not completed.wait(30):
                    self._send(504, {"jsonrpc": "2.0", "id": request["id"],
                                     "error": {"code": -32000, "message": "Blender did not answer in time"}})
                    return
                self._send(200, result["response"])

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="muapi-local-mcp", daemon=True)
        self.thread.start()

    @property
    def address(self):
        return "http://127.0.0.1:%d/mcp" % self.httpd.server_address[1]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def dispatch_one(self):
        try:
            request, completed, result = self.requests.get_nowait()
        except queue.Empty:
            return False
        response = {"jsonrpc": "2.0", "id": request.get("id")}
        try:
            response["result"] = self._dispatch(request.get("method"), request.get("params") or {})
        except Exception as error:
            response["error"] = {"code": -32603, "message": str(error)[:500]}
        result["response"] = response
        completed.set()
        return True

    def _dispatch(self, method, params):
        if method == "initialize":
            return {"protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "muapi-blender", "version": "0.1.0"}}
        if method == "notifications/initialized":
            return {}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method != "tools/call":
            raise ValueError("Unsupported MCP method")
        name = params.get("name")
        args = params.get("arguments") or {}
        content = self._tool(name, args)
        return {"content": [{"type": "text", "text": json.dumps(content, ensure_ascii=False)}],
                "isError": False}

    def _tool(self, name, args):
        if name == "inspect_scene":
            scene = self.manager._mcp_scene()
            return scene
        if name == "list_jobs":
            return self.manager._mcp_jobs()
        if name == "list_models":
            return self.manager._mcp_models(args.get("lane", "MODEL_3D"))
        if name == "quote_current_generation":
            return self.manager._mcp_quote()
        if name == "get_generation_quote":
            return self.manager._mcp_get_quote()
        if name == "approve_generation":
            if args.get("approval") != "APPROVE":
                raise ValueError('Explicit approval is required: set approval to "APPROVE"')
            token = args.get("quote_id", "")
            return self.manager._mcp_approve(token)
        raise ValueError("Unknown MuAPI Blender tool")


TOOLS = [
    {"name": "inspect_scene", "description": "Read the active Blender scene, object names and transforms, camera, and timeline range.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "list_jobs", "description": "Read active and recent MuAPI jobs with statuses and downloaded result paths.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "list_models", "description": "List enabled models from the account's live MuAPI catalog for one workflow lane.",
     "inputSchema": {"type": "object", "properties": {"lane": {"type": "string", "enum": ["MODEL_3D", "IMAGE", "VIDEO", "AUDIO", "UTILITY"]}}, "additionalProperties": False}},
    {"name": "quote_current_generation", "description": "Prepare an estimate for the currently loaded Studio model and inputs. This does not submit generation.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "get_generation_quote", "description": "Read the current quote after quote_current_generation has finished.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "approve_generation", "description": "Submit the exact prepared payload only after explicitly approving its quote.",
     "inputSchema": {"type": "object", "properties": {"quote_id": {"type": "string"}, "approval": {"type": "string", "enum": ["APPROVE"]}}, "required": ["quote_id", "approval"], "additionalProperties": False}},
]
