# Blood Arena - сервер для игры по сети (только стандартная библиотека Python 3)
# Положите этот файл в одну папку с blood-arena.html и запустите:  python server.py
import http.server, socketserver, json, os, socket, sys, time, threading

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()
PLAYERS = {}
INBOX = {}


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return '127.0.0.1'
    finally:
        s.close()


def index_file():
    if os.path.exists(os.path.join(ROOT, 'index.html')):
        return 'index.html'
    for f in sorted(os.listdir(ROOT)):
        if f.lower().endswith('.html'):
            return f
    return 'index.html'


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        b = json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith('/api/ping'):
            with LOCK:
                return self.send_json({'ok': 1, 'players': len(PLAYERS)})
        if self.path in ('/', '/index.html'):
            self.path = '/' + index_file()
        return super().do_GET()

    def do_POST(self):
        if not self.path.startswith('/api/sync'):
            return self.send_json({}, 404)
        try:
            n = int(self.headers.get('Content-Length', 0))
            d = json.loads(self.rfile.read(n) or b'{}')
        except Exception:
            return self.send_json({}, 400)
        pid = str(d.get('id', ''))[:20]
        if not pid:
            return self.send_json({}, 400)
        now = time.time()
        with LOCK:
            st = d.get('st') or {}
            st['t'] = now
            st['id'] = pid
            PLAYERS[pid] = st
            INBOX.setdefault(pid, [])
            for h in (d.get('hits') or [])[:20]:
                to = str(h.get('to'))
                if to in INBOX and to != pid:
                    INBOX[to].append({'t': 'hit', 'from': pid, 'dmg': float(h.get('dmg', 0))})
            for s in (d.get('shots') or [])[:6]:
                for o in INBOX:
                    if o != pid:
                        INBOX[o].append({'t': 'shot', 'from': pid, 'w': s})
            for k in [k for k, v in PLAYERS.items() if now - v['t'] > 6]:
                del PLAYERS[k]
                INBOX.pop(k, None)
            ev = INBOX.get(pid, [])[-60:]
            INBOX[pid] = []
            others = [v for k, v in PLAYERS.items() if k != pid]
        self.send_json({'players': others, 'ev': ev})


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == '__main__':
    ip = lan_ip()
    print('=' * 50)
    print(' BLOOD ARENA - сервер запущен')
    print(' Игра:', index_file())
    print(' Откройте в браузере (на этом и на других устройствах в той же Wi-Fi/LAN сети):')
    print('     http://%s:%d' % (ip, PORT))
    print(' Остановить сервер: Ctrl+C')
    print('=' * 50)
    try:
        Server(('0.0.0.0', PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        print('Сервер остановлен')
