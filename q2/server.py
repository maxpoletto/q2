"""Serve one in-memory snapshot on a private loopback port."""

import argparse
from base64 import b64decode
from datetime import date
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.client import HTTPException
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from tempfile import NamedTemporaryFile
from threading import Lock
import webbrowser

from . import commands, edits, fixed, history, native, rates, statement_import
from .quicken import BackupError
from .snapshot import load, native_snapshot
from .updates import Updates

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
    "/account-history.mjs": ("account-history.mjs", "text/javascript"),
    "/plot.mjs": ("plot.mjs", "text/javascript"),
    "/money.mjs": ("money.mjs", "text/javascript"),
    "/market.mjs": ("market.mjs", "text/javascript"),
    "/chart.umd.js": ("chart.umd.js", "text/javascript"),
    "/transfers.mjs": ("transfers.mjs", "text/javascript"),
    "/statements.mjs": ("statements.mjs", "text/javascript"),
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

    def authenticated(self):
        headers = self.headers.get_all("Authorization", [])
        return len(headers) == 1 and secrets.compare_digest(headers[0].encode(), self.server.authorization)

    def do_GET(self):
        if (self.headers.get_all("Host") != [self.server.host]
                or self.headers.get_all("Origin") not in (None, [self.server.origin])):
            return self.send_error(403)
        if self.path == "/snapshot":
            if not self.authenticated():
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

    do_HEAD = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = unsupported

    def do_POST(self):
        if self.path not in ('/settings','/market','/statement'):
            return self.unsupported()
        if (not self.server.has_register or self.headers.get_all('Host') != [self.server.host] or
                self.headers.get_all('Origin') != [self.server.origin] or not self.authenticated()):
            return self.send_error(403)
        if self.headers.get_all('Content-Type') != ['application/json']:
            return self.send_error(415)
        try:
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or 'Transfer-Encoding' in self.headers:
                raise ValueError
            size = int(lengths[0])
            limit = 7*1024*1024 if self.path=='/statement' else 4096
            if not 0 < size <= limit:
                return self.send_error(413)
            request = json.loads(self.rfile.read(size).decode('utf-8'))
            if not isinstance(request,dict):
                raise ValueError
            if self.path=='/statement':
                if not self.server.file or not self.server.market or not self.server.market.store:
                    return self.send_error(403)
                return self.json_response(self.server.statement(request))
            if self.path == '/market':
                if not self.server.market:
                    return self.send_error(403)
                if request.get('action') == 'updates':
                    updates = self.server.updates
                    if not updates:
                        return self.send_error(403)
                    if set(request)=={'action','command'}:
                        updates.configure(request['command'])
                    elif set(request)!={'action'}:
                        raise ValueError
                    return self.json_response(updates.status())
                if not request.keys() <= {'action','account','security','day','base','target','start','end'}:
                    raise ValueError
                return self.json_response(self.server.market.query(request.pop('action'),**request))
            if request.get('action') not in ('account','link','unlink','review','reopen',
                                             'rates','price','watch','listing','feed'):
                raise ValueError
            if request['action'] == 'rates':
                if 'day' in request:
                    day = request.pop('day')
                    if (not isinstance(day,str) or date.fromisoformat(day).isoformat() != day
                            or day > date.today().isoformat()):
                        raise ValueError
                else:
                    day = None
                if set(request) != {'revision','action'} or type(request['revision']) is not int:
                    raise ValueError
                try:
                    request['quotes'] = rates.fetch_on(day) if day else rates.fetch()
                    if not request['quotes']:
                        return self.send_error(404)
                except (HTTPException,OSError,ValueError):
                    return self.send_error(502)
            elif not self.server.file:
                return self.send_error(403)
            settings = self.server.save(request)
        except edits.Conflict:
            return self.send_error(409)
        except (ValueError, KeyError, RecursionError):
            return self.send_error(400)
        except ConnectionError:
            # A new chart range can cancel a response already in flight.
            return
        except (OSError, BackupError, sqlite3.Error):
            return self.send_error(503)
        self.json_response(settings)

    def json_response(self, result):
        body = json.dumps(result, allow_nan=False).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def compressed(data):
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return gzip.compress(encoded.encode(), compresslevel=5)


class RegisterServer(ThreadingHTTPServer):
    def __init__(self, data, path=None):
        self.has_register = data is not None
        self.snapshot = compressed(data)
        self.market = getattr(data, 'market', None)
        self.references = getattr(data,'references',[])
        self.statements = {}
        self.lock = Lock()
        settings = (data or {}).get('settings',{})
        self.file = path.resolve() if path and settings.get('version',0) >= 2 else None
        self.identity = self.file.stat() if self.file else None
        self.uuid = settings.get('uuid')
        token = secrets.token_urlsafe(32)
        self.authorization = ("Bearer " + token).encode()
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.url = self.origin + "/#" + token
        self.updates = Updates(self.market) if self.file and self.market and self.market.store else None
        if self.updates:
            self.updates.start_worker()

    def server_close(self):
        if getattr(self,'updates',None):
            self.updates.close()
        super().server_close()

    def statement(self, request):
        with self.lock:
            action = request.pop('action')
            if action=='open':
                if set(request)!={'content','revision'} or not isinstance(request['content'],str):
                    raise ValueError
                raw = b64decode(request['content'],validate=True)
                try:
                    file = statement_import.File(raw)
                except ValueError as exc:
                    return dict(error=str(exc))
                token = secrets.token_urlsafe(24)
                index,account = 0,None
            else:
                token = request.pop('session')
                if not isinstance(token,str) or token not in self.statements:
                    raise ValueError
                file = self.statements[token]
                if action=='cancel':
                    del self.statements[token]
                    return {}
                if action=='confirm':
                    return self.confirm_statement(token,file,request)
                if action!='preview' or set(request)!={'revision','index','account'}:
                    raise ValueError
                index,account = request['index'],request['account']
            with history.connect(*self.market.store) as db:
                result = file.preview(db,index,account)
                statement_import.compare(db,self.market,result)
            if type(request['revision']) is not int or result['revision']!=request['revision']:
                raise edits.Conflict
            if action=='open':
                if len(self.statements)>=4:
                    del self.statements[next(iter(self.statements))]
                self.statements[token] = file
            return dict(result,session=token)

    def confirm_statement(self, token, file, fields):
        if set(fields)!={'index','account','revision','key','choices'}:
            raise ValueError
        with history.connect(*self.market.store,write=True) as db:
            receipt = file.confirm(db,**fields)
            data = native_snapshot(db,native.register_views(db),self.references,self.file)
            body = compressed(data)
        self.snapshot = body
        self.market = self.updates.book = data.market
        self.updates.start = history.ordinal(self.market.start) if self.market.start else None
        del self.statements[token]
        return receipt

    def save(self, request):
        with self.lock:
            data = json.loads(gzip.decompress(self.snapshot))
            action = request.pop('action')
            revision = request.pop('revision')
            values = request['quotes'] if action == 'rates' else request
            if not self.file:
                settings = data.setdefault('settings',dict(version=0,revision=0,accounts={},groups=[],links=[]))
                rows = {(r[0],r[2]):r for r in settings.get('rates',[])}
                for day,code,n,s in values:
                    rows[day,code] = [day,'EUR',code,fixed.display(n,s),'ECB']
                settings['rates'] = sorted(rows.values())
                if self.market:
                    self.market.rates = settings['rates']
                self.snapshot = compressed(data)
                return settings
            if not os.path.samestat(self.identity, self.file.stat()):
                raise BackupError('Opened file was replaced')
            try:
                settings = edits.save(self.file, self.uuid, revision, action, values)
            except edits.Conflict as exc:
                data['settings'] = exc.args[0]
                self.market.rates = data['settings']['rates']
                self.snapshot = compressed(data)
                raise
            data['settings'] = settings
            if self.updates and action in ('watch','listing','feed'):
                self.updates.wake.set()
            self.market.rates = settings['rates']
            self.snapshot = compressed(data)
            return settings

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
        with RegisterServer(data, path) as httpd:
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
