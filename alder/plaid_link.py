"""The Plaid Link browser handshake used to connect a card account.

Serves a small Link page on 127.0.0.1, opens the browser, exchanges the
public token for an access token, and saves it (plaid.save_token).
"""

import http.server
import json
import threading
import time
import webbrowser

from alder import plaid

LINK_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Plaid setup</title></head>
<body style="font-family:sans-serif;padding:40px">
<h2>Connect your account</h2>
<p id="status">Opening Plaid Link&hellip;</p>
<script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
<script>
var handler = Plaid.create({
  token: __LINK_TOKEN__,
  onSuccess: function (public_token, metadata) {
    document.getElementById('status').textContent = 'Connecting\u2026';
    fetch('/public-token', {
      method: 'POST',
      body: JSON.stringify({public_token: public_token})
    }).then(function (r) { return r.json(); }).then(function (d) {
      document.getElementById('status').textContent =
        d.ok ? 'Connected! You can close this page.' : ('Error: ' + d.error);
    });
  },
  onExit: function () {
    document.getElementById('status').textContent = 'Link closed.';
  }
});
handler.open();
</script>
</body></html>
"""


def link_access_token(port=8765, open_browser=True, status=None,
                      cancel=None, timeout=600):
    """Run the Plaid Link handshake; save and return a fresh access token.

    Serves the Link page on 127.0.0.1, opens the browser, and blocks until
    the user finishes — `status(msg)` reports progress, `cancel` (an Event)
    aborts, `timeout` bounds the wait. Raises RuntimeError on failure.
    """
    link_token = plaid._post(
        "/link/token/create",
        {"client_name": "Finance Dashboard",
         "country_codes": ["US"],
         "language": "en",
         "products": ["transactions"],  # balances + transaction history
         "user": {"client_user_id": "fintest-dashboard"}})["link_token"]
    done = threading.Event()
    exchanged = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            body = LINK_PAGE.replace("__LINK_TOKEN__",
                                     json.dumps(link_token)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            ok, err = False, "unknown endpoint"
            if self.path == "/public-token":
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    pt = json.loads(self.rfile.read(n))["public_token"]
                    token = plaid.exchange_public_token(pt)
                    plaid.save_token(token)
                    exchanged["token"] = token
                    ok, err = True, None
                except Exception as e:  # noqa: BLE001 — report to browser
                    err = str(e)
            body = json.dumps({"ok": ok, "error": err}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if ok:
                done.set()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    if status:
        status(f"Link page at {url} — connect your account in the browser")
    try:
        if open_browser:
            webbrowser.open(url)
        deadline = time.time() + timeout
        while not done.wait(0.2):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            if time.time() > deadline:
                raise RuntimeError("timed out waiting for Plaid Link")
    finally:
        server.shutdown()
        server.server_close()
    return exchanged.get("token", "")
