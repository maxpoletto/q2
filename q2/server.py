"""Serve one in-memory snapshot on a private loopback port."""

import argparse
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import NamedTemporaryFile
import webbrowser

from . import commands
from .quicken import BackupError
from .snapshot import load

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.css": ("app.css", "text/css"),
    "/model.mjs": ("model.mjs", "text/javascript"),
    "/search.mjs": ("search.mjs", "text/javascript"),
    "/navigation.mjs": ("navigation.mjs", "text/javascript"),
    "/register-table.mjs": ("register-table.mjs", "text/javascript"),
    "/reconciliation.mjs": ("reconciliation.mjs", "text/javascript"),
    "/details.mjs": ("details.mjs", "text/javascript"),
    "/sortable-table.js": ("sortable-table.js", "text/javascript"),
    "/app.mjs": ("app.mjs", "text/javascript"),
    "/accounts.mjs": ("accounts.mjs", "text/javascript"),
    "/money.mjs": ("money.mjs", "text/javascript"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Paths, headers and browser errors are private.
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        super().end_headers()

    def do_GET(self):
        if (self.headers.get_all("Host") != [self.server.host]
                or self.headers.get_all("Origin") not in (None, [self.server.origin])):
            return self.send_error(403)
        if self.path == "/snapshot":
            authorization = self.headers.get("Authorization", "").encode()
            if not secrets.compare_digest(authorization, self.server.authorization):
                return self.send_error(403)
            body = self.server.snapshot
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Type", "application/json")
        elif self.path in ASSETS:
            filename, mime = ASSETS[self.path]
            body = (WEB / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
        else:
            return self.send_error(404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def unsupported(self):
        self.send_error(405)

    do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = unsupported


class RegisterServer(ThreadingHTTPServer):
    def __init__(self, data):
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        self.snapshot = gzip.compress(encoded.encode(), compresslevel=5)
        token = secrets.token_urlsafe(32)
        self.authorization = ("Bearer " + token).encode()
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.url = self.origin + "/#" + token

    def handle_error(self, request, client_address):
        print("Q2 could not complete a browser request.", file=sys.stderr)


def _remember(config, source):
    config.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    temp = NamedTemporaryFile(dir=config.parent, delete=False)
    try:
        with temp:
            temp.write(str(source).encode("utf-8"))
        os.replace(temp.name, config)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] in commands.COMMANDS:
        return commands.run(argv)
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Commands: " + ", ".join(commands.COMMANDS))
    parser.add_argument("--references", type=Path, help="dated comparison CSV")
    parser.add_argument("file", nargs="?", type=Path, help="Q2 file, Quicken backup or reader SQLite export")
    parser.add_argument("--no-browser", action="store_true", help="print a private launch link")
    args = parser.parse_args(argv)
    config = Path.home() / ".config" / "q2" / "last-file"
    try:
        path = args.file
        if path is None and config.is_file():
            saved = Path(config.read_text("utf-8"))
            if saved.is_absolute() and saved.is_file():
                path = saved
            else:
                print("Previous file unavailable. Launch Q2 with a file path.", file=sys.stderr)
        data = None
        if path is not None:
            data = load(path, args.references) if args.references else load(path)
        elif args.references:
            raise ValueError("A comparison requires a register")
        with RegisterServer(data) as httpd:
            if args.file is not None:
                _remember(config, path.resolve())
            opened = False
            if not args.no_browser:
                try:
                    opened = webbrowser.open(httpd.url)
                except (OSError, webbrowser.Error):
                    pass
            if not opened:
                print(httpd.url, flush=True)
            print("Q2 is running locally. Press Ctrl-C to stop.", file=sys.stderr)
            httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, BackupError, ValueError):
        print("Could not open Q2. Check the file, configuration and local port access.",
              file=sys.stderr)
        return 1
    return 0
