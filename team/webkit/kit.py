"""Servers for trying out a page. Copied next to the code under test.

`FakeSite` serves the page with an API that only plays back the contract's story.
`RealSite` serves the page with the backend that was built.
"""
import inspect
import json
import os
import socket
import sys
import threading
import time
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import story

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def parse_time(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class FakeSite:
    def __init__(self):
        self.scenes, self.at = story.timeline(read("contract/api.json")), 0
        self.problems, self.lock = [], threading.Lock()
        handler = partial(_FakeHandler, self, directory=str(WEB))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, method, path, body):
        with self.lock:
            if method == "GET":
                if path in self.scenes[self.at]["reads"]:
                    return self.scenes[self.at]["reads"][path]
                expected = f"one of {sorted(self.scenes[self.at]['reads'])}"
            else:
                sent = {"method": method, "path": path, "body": body}
                # The next step of the story, or a repeat of the last one.
                for step in (self.at + 1, self.at):
                    if step < len(self.scenes) and self.scenes[step]["request"] == sent:
                        self.at = step
                        return self.scenes[step]["response"]
                following = self.scenes[self.at + 1:self.at + 2]
                expected = json.dumps(following[0]["request"]) if following else "nothing more"
            self.problems.append(f"The page sent {method} {path} {json.dumps(body)}, but the "
                                 f"contract's story has {expected} at this point.")
            return {"status": 501, "body": {"error": "Not in the contract's story."}}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _FakeHandler(SimpleHTTPRequestHandler):
    def __init__(self, site, *args, **kwargs):
        self.site = site
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.path.startswith("/api/"):
            self.answer()
        else:
            super().do_GET()

    def answer(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", "replace")
        reply = self.site.reply(self.command, self.path, body)
        data = b"" if reply["body"] is None else json.dumps(reply["body"]).encode()
        self.send_response(reply["status"])
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_PUT = do_PATCH = do_DELETE = answer

    def log_message(self, *args):
        pass


class RealSite:
    """`now` and `results` can be changed while the server is running."""

    def __init__(self, port=0, live_clock=False, data_dir=None):
        import uvicorn
        from bracket_pool.web import create_app
        sample = read("sample.json")
        self.problems, self.now, self.results = [], parse_time(sample["now"]), {}
        clock = (lambda: datetime.now().astimezone()) if live_clock else (lambda: self.now)
        # Only apps that save anything have a data_dir. Without it they stay in memory.
        saves = data_dir and "data_dir" in inspect.signature(create_app).parameters
        app = create_app(sample["bracket"], clock, lambda: dict(self.results), str(WEB),
                         **({"data_dir": data_dir} if saves else {}))
        sock = socket.socket()
        if os.name != "nt":  # Linux and macOS hold a port for a while after a restart.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning",
                                                    timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, args=([sock],), daemon=True)
        self.thread.start()
        deadline = time.time() + 10
        while not self.server.started:
            if time.time() > deadline or not self.thread.is_alive():
                raise RuntimeError("The app's server did not start.")
            time.sleep(0.02)

    def close(self):
        self.server.should_exit = True
        self.thread.join(5)


if __name__ == "__main__":  # used by `python -m team preview`
    site = RealSite(int(sys.argv[1]), live_clock=True, data_dir=sys.argv[2])
    print(f"Open {site.url} in your browser. Press Ctrl+C here to stop.", flush=True)
    try:
        while site.thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        site.close()
