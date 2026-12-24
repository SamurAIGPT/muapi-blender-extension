"""OAuth authorization-code flow for MuAPI desktop clients using PKCE."""
import base64
import hashlib
import http.server
import json
import secrets
import threading
import urllib.parse
import urllib.request
import webbrowser

SCOPES = "generate:write generate:read files:write account:read"


def pkce_pair(verifier=None):
    verifier = verifier or secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _json_request(url, body, timeout=20):
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _form_request(url, values, timeout=20):
    request = urllib.request.Request(url, data=urllib.parse.urlencode(values).encode("ascii"),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


class LoopbackOAuth:
    def __init__(self, authorize_url, *, timeout=300):
        self.authorize_url = authorize_url.rstrip("/")
        self.timeout = timeout
        self.state = secrets.token_urlsafe(32)
        self.verifier, self.challenge = pkce_pair()
        self.callback = threading.Event()
        self.code = ""
        self.error = ""
        flow = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                values = urllib.parse.parse_qs(parsed.query)
                if parsed.path != "/callback":
                    self.send_error(404)
                    return
                flow.code = (values.get("code") or [""])[0]
                flow.error = (values.get("error_description") or values.get("error") or [""])[0]
                returned_state = (values.get("state") or [""])[0]
                if returned_state != flow.state:
                    flow.error = "OAuth state validation failed"
                body = ("MuAPI connected. Return to Blender." if flow.code and not flow.error
                        else "MuAPI sign-in was not completed. Return to Blender and try again.").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                flow.callback.set()
                threading.Thread(target=flow.server.shutdown, daemon=True).start()

            def log_message(self, format, *args):
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.redirect_uri = f"http://127.0.0.1:{self.server.server_address[1]}/callback"
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

    def cancel(self):
        self.callback.set()
        threading.Thread(target=self.server.shutdown, daemon=True).start()

    def authorize(self, api_server, client_name="MuAPI Blender"):
        api_server = api_server.rstrip("/")
        try:
            registration = _json_request(api_server + "/oauth/register", {
                "client_name": client_name,
                "redirect_uris": [self.redirect_uri],
                "token_endpoint_auth_method": "none",
                "scope": SCOPES,
            })
            client_id = registration.get("client_id")
            if not client_id:
                raise ValueError("MuAPI did not return a public OAuth client ID")
            query = urllib.parse.urlencode({
                "response_type": "code", "client_id": client_id, "redirect_uri": self.redirect_uri,
                "scope": SCOPES, "state": self.state, "code_challenge": self.challenge,
                "code_challenge_method": "S256",
            })
            if not webbrowser.open(self.authorize_url + "?" + query):
                raise ValueError("Could not open the browser; check your system browser settings")
            if not self.callback.wait(self.timeout):
                raise TimeoutError("MuAPI sign-in timed out")
            if self.error:
                raise ValueError(self.error)
            if not self.code:
                raise ValueError("MuAPI returned no authorization code")
            tokens = _form_request(api_server + "/oauth/token", {
                "grant_type": "authorization_code", "client_id": client_id,
                "code": self.code, "redirect_uri": self.redirect_uri,
                "code_verifier": self.verifier,
            })
            if not tokens.get("access_token") or not tokens.get("refresh_token"):
                raise ValueError("MuAPI returned an incomplete token response")
            tokens["client_id"] = client_id
            return tokens
        finally:
            try:
                self.server.shutdown()
            except Exception:
                pass
            self.server.server_close()


def refresh_tokens(api_server, client_id, refresh_token):
    tokens = _form_request(api_server.rstrip("/") + "/oauth/token", {
        "grant_type": "refresh_token", "client_id": client_id, "refresh_token": refresh_token,
    })
    if not tokens.get("access_token") or not tokens.get("refresh_token"):
        raise ValueError("MuAPI returned an incomplete refresh response")
    return tokens
