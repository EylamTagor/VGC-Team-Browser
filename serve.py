#!/usr/bin/env python3
"""Serve the team browser at http://localhost:8000 (stdlib only).

    python3 serve.py
"""

import argparse
import functools
import http.server
import os
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.path = "/web/index.html"
        return super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")  # always see a fresh scrape
        super().end_headers()

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("-p", "--port", type=int, default=8000)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(os.path.join(ROOT, "data", "teams.json")):
        raise SystemExit("No data/teams.json yet -- run: python3 scrape.py")

    handler = functools.partial(Handler, directory=ROOT)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    url = "http://localhost:%d/" % args.port
    print("Team browser on %s  (ctrl-c to stop)" % url)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
