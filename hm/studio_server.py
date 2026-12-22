"""只读、本机可访问的主编台。"""
import json
import os
import re
import secrets
import stat
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from . import reader, research, session, workflow

_KEY = r'L-[0-9a-f]{20}'
_PREVIEW = re.compile(rf'/preview/({_KEY})/v([1-9][0-9]*)/(index\.html|[0-9]{{2,}}\.png)')


def _fingerprint(key, state):
    """仅校验当前版本元数据，不扫历史版本，也不跟随符号链接。"""
    folder = session._folder(key)
    paths = [folder / 'STATE.md']
    if state.get('阶段') == '预览':
        preview = folder / f"v{state['预览版本']}"
        if preview.is_symlink():
            raise ValueError('预览异常')
        paths.extend(preview.iterdir())
    if state.get('研究编号'):
        paths.extend(research._folder(state['研究编号']).iterdir())
    stats = []
    for path in sorted(paths):
        meta = path.lstat()
        stats.append((path, meta.st_mode, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns))
    return tuple(stats)


def _read_preview(key, version, name):
    state = session._read(key)
    if state.get('阶段') != '预览' or state.get('预览版本') != version:
        raise ValueError('预览不存在')
    # 从当前目录逐级打开，禁止任意一级符号链接，避免路径替换竞态。
    root = Path(session.ROOT)
    parts = [*(root.parts[1:] if root.is_absolute() else root.parts), key, f'v{version}', name]
    if any(part in ('..', '.') for part in parts):
        raise ValueError('路径无效')
    fd = os.open('/' if root.is_absolute() else '.', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, part in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW
            if index < len(parts) - 1:
                flags |= os.O_DIRECTORY
            new_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = new_fd
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('预览不存在')
        with os.fdopen(fd, 'rb') as file:
            fd = -1
            return file.read()
    finally:
        if fd != -1:
            os.close(fd)


def _server(port, tonight=None):
    lock = Lock()
    cache = {}
    ticket = secrets.token_urlsafe(32)
    session_key = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, format, *args):
            pass

        def _response(self, status, body, kind, preview=False):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('X-Frame-Options', 'DENY')
            csp = ("default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                   "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            if not preview:
                csp += "; script-src 'unsafe-inline'; connect-src 'self'"
            self.send_header('Content-Security-Policy', csp)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _json(self, status, data):
            self._response(status, json.dumps(data, ensure_ascii=False).encode('utf8'), 'application/json; charset=utf-8')

        def send_error(self, code, message=None, explain=None):
            self._json(code, {'error': '请求无效'})

        def _allowed(self):
            host = f'127.0.0.1:{self.server.server_port}'
            hosts = self.headers.get_all('Host') or []
            origins = self.headers.get_all('Origin') or []
            return hosts == [host] and (not origins or origins == [f'http://{host}'])

        def _enter(self):
            # 首次打开后立即移除 URL 中的一次性票据。浏览器会话只在这个进程有效。
            nonlocal ticket
            cookie = f'hm_studio_{self.server.server_port}={session_key}'
            with lock:
                if ticket and self.command == 'GET' and self.path == '/?entry=' + ticket:
                    ticket = None
                    self.send_response(303)
                    self.send_header('Location', '/?key=home' if tonight is not None else '/')
                    self.send_header('Set-Cookie', cookie + '; HttpOnly; SameSite=Strict; Path=/')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('Referrer-Policy', 'no-referrer')
                    self.end_headers()
                    return False
            if cookie not in [v.strip() for v in self.headers.get('Cookie', '').split(';')]:
                self._json(403, {'error': '请使用本次启动的主编台入口'})
                return False
            return True

        def do_GET(self):
            if not self._allowed():
                self._json(403, {'error': '请求未获授权'})
                return
            if not self._enter():
                return
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                return self._json(400, {'error': '请求无效'})
            if parsed.path in ('/', '/index.html', '/api/studio'):
                query = parse_qs(parsed.query, keep_blank_values=True)
                if set(query) - {'key'} or len(query.get('key', [])) > 1:
                    self._json(400, {'error': '请求无效'})
                    return
                key = query.get('key', [None])[0]
                if key not in (None, 'home') and not re.fullmatch(_KEY, key):
                    self._json(400, {'error': '编号无效'})
                    return
                if parsed.path != '/api/studio':
                    try:
                        body = Path(__file__).with_name('studio.html').read_bytes()
                        return self._response(200, body, 'text/html; charset=utf-8')
                    except OSError:
                        return self._json(503, {'error': '主编台暂不可用'})
                result = {'steps': [{'name': name, 'prompt': prompt} for name, prompt in workflow.STEPS],
                          'works': [], 'work': None, 'tonight': None}
                try:
                    result['tonight'] = tonight() if callable(tonight) else tonight
                    with lock:
                        works = session.listing()
                        result['works'] = works
                        selected = (works[0]['本地编号'] if key is None and len(works) == 1 else key)
                        if selected not in (None, 'home'):
                            state = session._read(selected)
                            signature = _fingerprint(selected, state)
                            cached = cache.get(selected)
                            if cached is None or cached[0] != signature:
                                work = session.resume(selected)
                                cache.clear()
                                cache[selected] = (signature, work)
                            else:
                                work = cached[1]
                            # 预览用本机相对路由，绝对文件路径无需发给浏览器。
                            result['work'] = {k: v for k, v in work.items() if k != '预览'}
                except Exception:
                    result['error'] = '暂时无法读取本地进度，请核对文件'
                self._json(200, result)
                return
            match = _PREVIEW.fullmatch(parsed.path)
            if match and not parsed.query:
                key, version, name = match.groups()
                try:
                    body = _read_preview(key, int(version), name)
                    self._response(200, body, 'text/html; charset=utf-8' if name == 'index.html' else 'image/png', preview=True)
                except (OSError, ValueError, TypeError, KeyError):
                    self._json(404, {'error': '预览不存在'})
                return
            self._json(404, {'error': '找不到页面'})

        do_HEAD = do_GET

        def do_POST(self):
            self._json(405, {'error': '只读服务'})

        do_PUT = do_DELETE = do_PATCH = do_POST

    server = reader._ReaderServer(('127.0.0.1', port), Handler)
    server.entry = '/?entry=' + ticket
    return server


def serve(port, tonight=None, open_browser=False):
    with _server(port, tonight) as server:
        url = f'http://127.0.0.1:{server.server_port}{server.entry}'
        print(f'主编台 {url}', flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
