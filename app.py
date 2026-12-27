# -*- coding: utf-8 -*-
"""AB神社 PC 移植版 —— 本地 HTTP 服务 + Edge 应用窗口"""
import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP_NAME = 'AB神社 PC版'
APP_VER = '2.4.7'
CONFIG_URL = 'https://abyz.ren/ab/encryption'
CONFIG_KEY = b'5211314'
DEFAULT_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Gecko/20100101 Firefox/46.0'
UA_FIREFOX27 = 'Mozilla/5.0 (Windows NT 6.3; WOW64; rv:27.0) Gecko/20100101 Firefox/27.0'

BASE_DIR = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
WEB_DIR = BASE_DIR / 'web'


_DATA_DIR = None


def _writable(p):
    try:
        p.mkdir(parents=True, exist_ok=True)
        t = p / '.wtest'
        t.write_text('ok', 'utf-8')
        t.unlink()
        return True
    except Exception:
        return False


def _data_dir():
    global _DATA_DIR
    if _DATA_DIR is not None:
        return _DATA_DIR
    cands = []
    for env in ('APPDATA', 'LOCALAPPDATA'):
        v = os.environ.get(env)
        if v:
            cands.append(Path(v) / 'ABShrinePC')
    cands.append(Path(os.environ.get('TEMP', str(Path.home()))) / 'ABShrinePC')
    if getattr(sys, 'frozen', False):
        cands.append(Path(sys.executable).resolve().parent / 'data')
    else:
        cands.append(Path(__file__).resolve().parent / 'data')
    for c in cands:
        if _writable(c):
            _DATA_DIR = c
            return c
    _DATA_DIR = Path(os.environ.get('TEMP', '.'))
    return _DATA_DIR


SETTINGS_FILE = _data_dir() / 'settings.json'
_settings_lock = threading.Lock()


def load_settings():
    with _settings_lock:
        try:
            return json.loads(SETTINGS_FILE.read_text('utf-8'))
        except Exception:
            return {}


def save_settings(s):
    with _settings_lock:
        try:
            SETTINGS_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=1), 'utf-8')
        except Exception:
            pass


# ---------- HTTP helpers ----------
def _ctx(verify=True):
    c = ssl.create_default_context()
    if not verify:
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
    return c


def urlopen_retry(req, timeout=15):
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=_ctx(True))
    except ssl.SSLError:
        return urllib.request.urlopen(req, timeout=timeout, context=_ctx(False))


def rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for b in data:
        i = (i + 1) & 0xFF
        t = s[i]
        j = (j + t) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + t) & 0xFF])
    return bytes(out)


# ---------- config / list ----------
_cfg_lock = threading.Lock()
_cfg = {'t': 0.0, 'data': None}


def get_config(force=False):
    with _cfg_lock:
        if not force and _cfg['data'] and time.time() - _cfg['t'] < 60:
            return _cfg['data']
    req = urllib.request.Request(CONFIG_URL, headers={'User-Agent': DEFAULT_UA})
    raw = urlopen_retry(req, 10).read().strip()
    txt = raw.decode('ascii', 'ignore').strip()
    if txt and len(txt) % 2 == 0 and re.fullmatch(r'[0-9a-fA-F]+', txt):
        data = bytes.fromhex(txt)
    else:
        data = raw
    dec = rc4(CONFIG_KEY, data)
    cfg = json.loads(dec.decode('gbk', 'replace'))
    ua_raw = str(cfg.get('协议头', '') or '')
    ua = ua_raw
    if ':' in ua_raw:
        k, v = ua_raw.split(':', 1)
        if k.strip().lower() == 'user-agent':
            ua = v
    out = {
        'version': str(cfg.get('版本', '') or ''),
        'cover': str(cfg.get('封面', '') or ''),
        'verify': str(cfg.get('验证站', '') or ''),
        'buy': str(cfg.get('发卡站', '') or ''),
        'qq': str(cfg.get('QQ频道', '') or ''),
        'update': str(cfg.get('更新地址', '') or ''),
        'cookie': str(cfg.get('cookie', '') or ''),
        'ua': (ua.strip() or DEFAULT_UA),
    }
    with _cfg_lock:
        _cfg['t'] = time.time()
        _cfg['data'] = out
    return out


_list_lock = threading.Lock()
_list_cache = {'t': 0.0, 'items': None, 'cover': ''}


def get_items(force=False):
    cfg = get_config(force=force)
    cover = cfg['cover']
    with _list_lock:
        if (not force and _list_cache['items'] is not None and _list_cache['cover'] == cover
                and time.time() - _list_cache['t'] < 300):
            return _list_cache['items'], _list_cache['t']
    req = urllib.request.Request(cover, headers={'User-Agent': cfg['ua']})
    text = urlopen_retry(req, 20).read().decode('utf-8', 'replace')
    i = text.find('@！@')
    if i >= 0:
        j = text.find('@！@', i + 3)
        body = text[i + 3:j] if j >= 0 else text[i + 3:]
    else:
        body = text
    items = []
    for line in body.split('\n'):
        line = line.strip()
        if not line:
            continue
        seg = line.split('@')
        if len(seg) < 3:
            continue
        img, title, url = seg[0].strip(), seg[1].strip(), '@'.join(seg[2:]).strip()
        if not url.startswith(('http://', 'https://')):
            continue
        items.append({'img': img, 'title': title, 'url': url})
    with _list_lock:
        _list_cache['items'] = items
        _list_cache['t'] = time.time()
        _list_cache['cover'] = cover
    return items, _list_cache['t']


# ---------- images ----------
_img_lock = threading.Lock()
_img_cache = OrderedDict()
IMG_CACHE_MAX = 400


def fetch_image(url):
    with _img_lock:
        if url in _img_cache:
            _img_cache.move_to_end(url)
            return _img_cache[url]
    cfg = get_config()
    req = urllib.request.Request(url, headers={'User-Agent': cfg['ua']})
    up = urlopen_retry(req, 15)
    ctype = up.headers.get('Content-Type') or 'image/jpeg'
    data = up.read()
    with _img_lock:
        _img_cache[url] = (ctype, data)
        while len(_img_cache) > IMG_CACHE_MAX:
            _img_cache.popitem(last=False)
    return ctype, data


# ---------- card / vip ----------
def pc_udid():
    s = load_settings()
    if s.get('udid'):
        return s['udid']
    guid = ''
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography') as k:
            guid = str(winreg.QueryValueEx(k, 'MachineGuid')[0])
    except Exception:
        guid = str(uuid.getnode())
    udid = hashlib.md5(('abshrine-pc:' + guid).encode('utf-8')).hexdigest()[:16]
    s['udid'] = udid
    save_settings(s)
    return udid


def decode_u(s):
    return re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), s or '')


def mask_card(card):
    if len(card) <= 6:
        return card[:2] + '***'
    return card[:4] + '****' + card[-4:]


def verify_card(card):
    card = (card or '').strip()
    if not card:
        return {'ok': False, 'msg': '请输入卡密'}
    try:
        cfg = get_config()
        verify_url = cfg.get('verify') or 'https://abyz.ren/api/logon'
        udid = pc_udid()
        body = urllib.parse.urlencode({'user': card, 'password': '', 'udid': udid, 'time': str(int(time.time()))}).encode()
        req = urllib.request.Request(verify_url, data=body, headers={
            'Content-Type': 'application/x-www-form-urlencoded',
            'User-Agent': UA_FIREFOX27,
            'Connection': 'keep-alive',
        })
        raw = urlopen_retry(req, 12).read()
    except Exception as e:
        return {'ok': False, 'msg': '网络错误：%s' % e}
    text = ''
    for enc in ('utf-8', 'gbk', 'latin1'):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    text = decode_u(text)
    if '登录成功' not in text:
        m = re.search(r'"msg"\s*:\s*"([^"]*)"', text)
        msg = m.group(1) if m else (text.strip()[:120] or '验证失败')
        return {'ok': False, 'msg': msg}
    m = re.search(r'"vipExpTime"\s*:\s*"?(\d+)"?', text)
    st = re.search(r'"state"\s*:\s*"([^"]*)"', text)
    state = st.group(1) if st else ''
    if state != 'y':
        return {'ok': False, 'msg': '卡密已绑定其他设备'}
    exp = int(m.group(1)) if m else 0
    if exp > 10 ** 11:
        exp //= 1000
    now = int(time.time())
    if exp <= now:
        return {'ok': False, 'msg': '卡密已过期'}
    exp_text = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(exp))
    return {'ok': True, 'exp': exp, 'exp_text': exp_text, 'msg': '登录成功'}


def vip_status(refresh=False):
    s = load_settings()
    card = (s.get('card') or '').strip()
    out = {'ok': True, 'vip': False, 'exp': 0, 'exp_text': '', 'has_card': bool(card),
           'masked': mask_card(card) if card else '', 'udid': pc_udid(), 'msg': ''}
    if not card:
        return out
    r = verify_card(card)
    if r.get('ok'):
        out.update({'vip': True, 'exp': r['exp'], 'exp_text': r['exp_text'], 'msg': '登录成功'})
    else:
        out['msg'] = r.get('msg', '')
    return out


# ---------- download tasks ----------
_dl_lock = threading.Lock()
_dl_tasks = {}


def start_download(url, title):
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]+', '_', title or 'video').strip(' .')[:100] or 'video'
    dl_dir = Path.home() / 'Downloads' / 'AB神社'
    dl_dir.mkdir(parents=True, exist_ok=True)
    dest = dl_dir / (safe + '.mp4')
    n = 1
    while dest.exists():
        dest = dl_dir / ('%s (%d).mp4' % (safe, n))
        n += 1
    tid = uuid.uuid4().hex[:12]
    task = {'state': 'running', 'done': 0, 'total': 0, 'path': str(dest), 'error': '', 'name': dest.name}
    with _dl_lock:
        _dl_tasks[tid] = task

    def run():
        try:
            cfg = get_config()
            req = urllib.request.Request(url, headers={'User-Agent': cfg['ua'], 'Cookie': cfg['cookie']})
            up = urlopen_retry(req, 30)
            try:
                task['total'] = int(up.headers.get('Content-Length') or 0)
            except Exception:
                task['total'] = 0
            part = str(dest) + '.part'
            with open(part, 'wb') as f:
                while True:
                    chunk = up.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    task['done'] += len(chunk)
            os.replace(part, dest)
            task['state'] = 'done'
        except Exception as e:
            task['state'] = 'error'
            task['error'] = str(e)
            try:
                p = str(dest) + '.part'
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass

    threading.Thread(target=run, daemon=True).start()
    return tid


# ---------- HTTP handler ----------
_last_ping = {'t': 0.0}


class Handler(BaseHTTPRequestHandler):
    server_version = 'ABShrinePC/1.0'

    def log_message(self, fmt, *args):
        pass

    # -- helpers --
    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(b)
        except Exception:
            pass

    def _bytes(self, data, ctype, code=200, cache=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        if cache:
            self.send_header('Cache-Control', cache)
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def _file(self, path):
        try:
            data = path.read_bytes()
        except Exception:
            self.send_error(404)
            return
        ctype = {
            '.html': 'text/html; charset=utf-8',
            '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
            '.gif': 'image/gif', '.ico': 'image/x-icon', '.svg': 'image/svg+xml',
            '.css': 'text/css; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
        }.get(path.suffix.lower(), 'application/octet-stream')
        self._bytes(data, ctype, 200, 'no-cache')

    def _asset(self, rel):
        rel = urllib.parse.unquote(rel)
        base = (WEB_DIR / 'assets').resolve()
        try:
            p = (base / rel).resolve()
            if base not in p.parents and p != base:
                self.send_error(403)
                return
        except Exception:
            self.send_error(400)
            return
        if not p.is_file():
            self.send_error(404)
            return
        self._file(p)

    # -- GET --
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(u.query)
        path = u.path
        try:
            if path in ('/', '/index.html'):
                return self._file(WEB_DIR / 'index.html')
            if path.startswith('/assets/'):
                return self._asset(path[len('/assets/'):])
            if path == '/favicon.ico':
                p = WEB_DIR / 'assets' / 'app.ico'
                if p.exists():
                    return self._file(p)
                self.send_error(404)
                return
            if path == '/api/ping':
                _last_ping['t'] = time.time()
                return self._json({'ok': True})
            if path == '/api/config':
                cfg = get_config(force=qs.get('refresh', ['0'])[0] == '1')
                return self._json({
                    'ok': True, 'app_ver': APP_VER, 'version': cfg['version'],
                    'buy': cfg['buy'], 'qq': cfg['qq'], 'update': cfg['update'],
                    'has_cover': bool(cfg['cover']),
                })
            if path == '/api/list':
                force = qs.get('refresh', ['0'])[0] == '1'
                items, t = get_items(force=force)
                return self._json({'ok': True, 'count': len(items), 'items': items, 'fetched_at': int(t)})
            if path == '/api/status':
                return self._json(vip_status())
            if path == '/api/image':
                url = qs.get('u', [''])[0]
                if not url.startswith(('http://', 'https://')):
                    return self._json({'ok': False, 'error': 'bad url'}, 400)
                try:
                    ctype, data = fetch_image(url)
                except Exception as e:
                    return self._json({'ok': False, 'error': str(e)}, 502)
                return self._bytes(data, ctype, 200, 'public, max-age=86400')
            if path == '/api/stream':
                return self._stream(qs, head=False)
            if path == '/api/download/status':
                tid = qs.get('id', [''])[0]
                with _dl_lock:
                    task = _dl_tasks.get(tid)
                if not task:
                    return self._json({'ok': False, 'error': 'no task'}, 404)
                return self._json({'ok': True, **task})
            if path == '/api/open':
                url = qs.get('u', [''])[0]
                if url.startswith(('http://', 'https://')):
                    try:
                        webbrowser.open(url)
                    except Exception:
                        pass
                    return self._json({'ok': True})
                return self._json({'ok': False}, 400)
            self.send_error(404)
        except Exception as e:
            try:
                self._json({'ok': False, 'error': str(e)}, 500)
            except Exception:
                pass

    def do_HEAD(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == '/api/stream':
            return self._stream(urllib.parse.parse_qs(u.query), head=True)
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        u = urllib.parse.urlsplit(self.path)
        path = u.path
        try:
            n = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(n) if n else b''
            try:
                body = json.loads(raw.decode('utf-8') or '{}')
            except Exception:
                body = {}
            if path == '/api/card':
                card = str(body.get('card', '')).strip()
                r = verify_card(card)
                if r.get('ok'):
                    s = load_settings()
                    s['card'] = card
                    save_settings(s)
                return self._json(r)
            if path == '/api/download/start':
                url = str(body.get('u', ''))
                title = str(body.get('title', 'video'))
                if not url.startswith(('http://', 'https://')):
                    return self._json({'ok': False, 'error': 'bad url'}, 400)
                tid = start_download(url, title)
                return self._json({'ok': True, 'id': tid})
            self.send_error(404)
        except Exception as e:
            try:
                self._json({'ok': False, 'error': str(e)}, 500)
            except Exception:
                pass

    def _stream(self, qs, head=False):
        url = qs.get('u', [''])[0]
        if not url.startswith(('http://', 'https://')):
            return self._json({'ok': False, 'error': 'bad url'}, 400)
        cfg = get_config()
        headers = {'User-Agent': cfg['ua']}
        if cfg.get('cookie'):
            headers['Cookie'] = cfg['cookie']
        rng = self.headers.get('Range')
        if rng:
            headers['Range'] = rng
        req = urllib.request.Request(url, headers=headers)
        try:
            up = urlopen_retry(req, 30)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        except Exception as e:
            self._json({'ok': False, 'error': str(e)}, 502)
            return
        status = getattr(up, 'status', 200) or 200
        self.send_response(status)
        self.send_header('Content-Type', 'video/mp4')
        for h in ('Content-Length', 'Content-Range', 'Last-Modified', 'ETag'):
            v = up.headers.get(h)
            if v:
                self.send_header(h, v)
        self.send_header('Accept-Ranges', up.headers.get('Accept-Ranges', 'bytes'))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if head:
            try:
                up.close()
            except Exception:
                pass
            return
        try:
            while True:
                chunk = up.read(64 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except Exception:
            pass
        finally:
            try:
                up.close()
            except Exception:
                pass


def pick_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def find_browsers():
    pf86 = os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')
    pf = os.environ.get('PROGRAMFILES', r'C:\Program Files')
    lad = os.environ.get('LOCALAPPDATA', '')
    cands = [
        os.path.join(pf, r'Google\Chrome\Application\chrome.exe'),
        os.path.join(pf86, r'Google\Chrome\Application\chrome.exe'),
        os.path.join(lad, r'Google\Chrome\Application\chrome.exe'),
        os.path.join(pf86, r'Microsoft\Edge\Application\msedge.exe'),
        os.path.join(pf, r'Microsoft\Edge\Application\msedge.exe'),
        os.path.join(lad, r'Microsoft\Edge\Application\msedge.exe'),
    ]
    return [c for c in cands if c and os.path.isfile(c)]


def main():
    port = pick_port()
    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/' % port
    profile = str(_data_dir() / 'browser-profile')

    proc = None
    for browser in find_browsers():
        for extra in ([], ['--no-sandbox', '--test-type']):
            args = [
                browser,
                '--app=' + url,
                '--user-data-dir=' + profile,
                '--window-size=1320,900',
                '--no-first-run',
                '--no-default-browser-check',
                '--disable-features=msEdgeFirstRunExperience',
                '--disable-background-mode',
                '--disable-sync',
                '--no-service-autorun',
            ] + extra
            try:
                proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, close_fds=True)
            except Exception:
                proc = None
                continue
            t0 = time.time()
            while time.time() - t0 < 8:
                time.sleep(0.3)
                if _last_ping['t'] > 0:
                    break
                if proc.poll() is not None:
                    break
            if _last_ping['t'] > 0 or proc.poll() is None:
                break
            proc = None
        if proc is not None:
            break
    if proc is None:
        webbrowser.open(url)

    # 页面每 2 秒 ping 一次；浏览器窗口关闭后 ping 停止，服务随之退出
    started = time.time()
    try:
        while True:
            time.sleep(0.5)
            alive = proc is not None and proc.poll() is None
            last = _last_ping['t']
            if alive:
                continue
            if last and time.time() - last < 6:
                continue
            if proc is None and not last and time.time() - started < 30:
                continue
            break
    except KeyboardInterrupt:
        pass
    try:
        srv.shutdown()
    except Exception:
        pass


if __name__ == '__main__':
    main()
