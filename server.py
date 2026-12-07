#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Blood Arena — сервер мультиплеера (только стандартная библиотека Python 3.6+).

Запуск:   python server.py            (порт 8000)
          python server.py --port 9000

Положите файл РЯДОМ с blood-arena.html — сервер сам отдаёт игру.
На компьютере-сервере откройте  http://localhost:8000  — этот игрок получает АДМИН-ПАНЕЛЬ.
Остальные открывают  http://<IP-сервера>:8000  (адреса печатаются при запуске).
Баны хранятся в файле bans.json рядом с сервером.
"""
import argparse, json, mimetypes, os, socket, sys, threading, time, uuid
from http.server import HTTPServer, BaseHTTPRequestHandler
try:
    from http.server import ThreadingHTTPServer
except ImportError:  # Python < 3.7
    from socketserver import ThreadingMixIn

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()
ROOMS = {}
KICKED = {}           # pid -> (причина, время)
BANFILE = os.path.join(ROOT, 'bans.json')
STALE = 20.0
MAPS = {'arena', 'city', 'forest', 'bridge', 'desert', 'snow', 'factory', 'rooftop', 'compound', 'tankland'}
MODES = {'dm', 'tdm', 'tank'}
RULES = {'classic', 'pistols', 'snipers', 'shotguns', 'melee', 'sandbox'}
LOCAL = {'127.0.0.1', '::1', '::ffff:127.0.0.1'}
OWN_IPS = set()


def load_bans():
    try:
        with open(BANFILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


BANS = load_bans()


def save_bans():
    try:
        with open(BANFILE, 'w', encoding='utf-8') as f:
            json.dump(BANS, f, ensure_ascii=False, indent=1)
    except Exception as e:
        print('Не удалось сохранить bans.json:', e)


def clean(s, n):
    return ''.join(c for c in str(s) if c.isprintable())[:n].strip()


def num(v, d=0.0):
    try:
        v = float(v)
        return v if v == v and abs(v) < 1e6 else d
    except Exception:
        return d


def is_admin(ip):
    return ip in LOCAL or ip in OWN_IPS


def feed(room, txt, skip=None):
    for pid, p in room['players'].items():
        if pid != skip:
            p['q'].append({'t': 'feed', 'txt': txt})


def gc(now):
    for rid in list(ROOMS):
        r = ROOMS[rid]
        for pid in list(r['players']):
            if now - r['players'][pid]['last'] > STALE:
                gone = r['players'].pop(pid)
                feed(r, '%s вышел' % gone['nick'])
        if not r['players'] and now - r['empty'] > 45:
            del ROOMS[rid]
        elif r['players']:
            r['empty'] = now
    for k in [k for k, v in KICKED.items() if now - v[1] > 120]:
        del KICKED[k]


def next_team(room):
    c = [0, 0]
    for p in room['players'].values():
        c[p['team']] += 1
    return 0 if c[0] <= c[1] else 1


def add_player(room, nick, ip):
    pid = uuid.uuid4().hex[:8]
    room['players'][pid] = {'nick': nick or 'Игрок', 'team': next_team(room) if room['mode'] == 'tdm' else 0,
                            'st': {'x': 0, 'y': 0, 'z': 0, 'yaw': 0, 'pit': 0, 'hp': 100, 'dead': 0, 'sh': 0},
                            'last': time.time(), 'k': 0, 'd': 0, 'q': [], 'alive': True, 'ip': ip,
                            'admin': is_admin(ip)}
    feed(room, '%s присоединился' % room['players'][pid]['nick'], pid)
    return pid


def entry(room, pid):
    p = room['players'][pid]
    return {'room': room['id'], 'pid': pid, 'team': p['team'], 'name': room['name'], 'map': room['map'],
            'mode': room['mode'], 'rule': room['rule'], 'admin': p['admin']}


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'BloodArena/2.0'

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8', extra=None, cache='no-store'):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Cache-Control', cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, b'')

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/list':
            with LOCK:
                gc(time.time())
                out = [{'id': r['id'], 'name': r['name'], 'map': r['map'], 'mode': r['mode'], 'rule': r['rule'],
                        'players': len(r['players']), 'max': r['max']} for r in ROOMS.values() if r['players']]
            return self._send(200, {'rooms': out})
        if path == '/api/music':
            return self._send(200, music_list())
        if path == '/api/ping':
            return self._send(200, {'ok': 1})
        if path == '/api/info':
            return self._send(200, {'ips': lan_ips(), 'port': self.server.server_address[1], 'rooms': len(ROOMS),
                                    'admin': is_admin(self.client_address[0])})
        self.static(path)

    def static(self, path):
        if path in ('/', ''):
            for n in ('blood-arena.html', 'index.html'):
                if os.path.isfile(os.path.join(ROOT, n)):
                    path = '/' + n
                    break
            else:
                hs = [f for f in os.listdir(ROOT) if f.lower().endswith('.html')]
                if hs:
                    path = '/' + hs[0]
        fp = os.path.realpath(os.path.join(ROOT, path.lstrip('/')))
        if not fp.startswith(ROOT + os.sep) or not os.path.isfile(fp) or fp.endswith(('.py', 'bans.json')):
            return self._send(404, b'Not found', 'text/plain; charset=utf-8')
        ct = mimetypes.guess_type(fp)[0] or 'application/octet-stream'
        if ct.startswith('text/') or ct in ('application/javascript', 'application/json'):
            ct += '; charset=utf-8'
        size = os.path.getsize(fp)
        rng = self.headers.get('Range')
        audio = ct.startswith(('audio/', 'video/'))
        cache = 'public, max-age=600' if audio else 'no-store'
        if rng and rng.startswith('bytes='):
            try:
                a, b = rng[6:].split(',')[0].split('-', 1)
                if a:
                    start = int(a)
                    end = int(b) if b else size - 1
                else:
                    start = max(0, size - int(b))
                    end = size - 1
                end = min(end, size - 1)
                if start > end or start >= size:
                    raise ValueError
            except Exception:
                return self._send(416, b'', 'text/plain', {'Content-Range': 'bytes */%d' % size})
            with open(fp, 'rb') as f:
                f.seek(start)
                data = f.read(end - start + 1)
            return self._send(206, data, ct, {'Content-Range': 'bytes %d-%d/%d' % (start, end, size), 'Accept-Ranges': 'bytes'}, cache)
        with open(fp, 'rb') as f:
            self._send(200, f.read(), ct, {'Accept-Ranges': 'bytes'}, cache)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            n = int(self.headers.get('Content-Length') or 0)
            data = json.loads(self.rfile.read(n) or b'{}') if n < 200000 else {}
        except Exception:
            return self._send(400, {'err': 'bad json'})
        now = time.time()
        ip = self.client_address[0]
        with LOCK:
            gc(now)
            if path in ('/api/create', '/api/join') and ip in BANS and not is_admin(ip):
                return self._send(200, {'err': 'Вы забанены на этом сервере'})
            if path == '/api/create':
                if len(ROOMS) >= 30:
                    return self._send(200, {'err': 'Слишком много серверов'})
                mode = data.get('mode') if data.get('mode') in MODES else 'dm'
                mp = 'tankland' if mode == 'tank' else (data.get('map') if data.get('map') in MAPS else 'arena')
                if mp == 'tankland' and mode != 'tank':
                    mp = 'arena'
                r = {'id': uuid.uuid4().hex[:6], 'name': clean(data.get('name'), 32) or 'Сервер', 'map': mp,
                     'mode': mode, 'rule': data.get('rule') if data.get('rule') in RULES else 'classic',
                     'max': max(2, min(16, int(num(data.get('max'), 8)))), 'players': {}, 'empty': now}
                ROOMS[r['id']] = r
                pid = add_player(r, clean(data.get('nick'), 16), ip)
                return self._send(200, entry(r, pid))
            if path == '/api/join':
                r = ROOMS.get(data.get('room'))
                if not r:
                    return self._send(200, {'err': 'Сервер не найден (возможно, закрыт)'})
                if len(r['players']) >= r['max']:
                    return self._send(200, {'err': 'Сервер заполнен'})
                pid = add_player(r, clean(data.get('nick'), 16), ip)
                return self._send(200, entry(r, pid))
            if path == '/api/leave':
                r = ROOMS.get(data.get('room'))
                if r and data.get('pid') in r['players']:
                    gone = r['players'].pop(data['pid'])
                    feed(r, '%s вышел' % gone['nick'])
                return self._send(200, {'ok': 1})
            if path == '/api/sync':
                return self.sync(data, now)
            if path == '/api/admin':
                return self.admin(data, ip)
        self._send(404, {'err': 'unknown'})

    def sync(self, data, now):
        r = ROOMS.get(data.get('room'))
        me = r['players'].get(data.get('pid')) if r else None
        if not me:
            k = KICKED.get(data.get('pid'))
            return self._send(200, {'err': k[0] if k else 'Вас отключили от сервера (таймаут)'})
        me['last'] = now
        st = data.get('st') or {}
        me['st'] = {k: num(st.get(k)) for k in ('x', 'y', 'z', 'yaw', 'pit', 'hp', 'dead', 'sh')}
        for ev in (data.get('ev') or [])[:40]:
            t = ev.get('t')
            if t == 'hit':
                v = r['players'].get(ev.get('to'))
                if v and v is not me and not v['st']['dead'] and not (r['mode'] == 'tdm' and v['team'] == me['team']):
                    v['q'].append({'t': 'hit', 'from': data['pid'], 'dmg': max(0, min(150, num(ev.get('dmg'))))})
            elif t == 'shell':
                for pid, p in r['players'].items():
                    if p is not me:
                        p['q'].append({'t': 'shell', 'from': data['pid'], 'p': ev.get('p'), 'v': ev.get('v')})
            elif t == 'dead' and me['alive']:
                me['alive'] = False
                me['d'] += 1
                by = r['players'].get(ev.get('by'))
                if by and by is not me:
                    by['k'] += 1
                    feed(r, '%s ➜ %s' % (by['nick'], me['nick']))
                else:
                    feed(r, '%s погиб' % me['nick'])
            elif t == 'alive':
                me['alive'] = True
        q, me['q'] = me['q'][:60], me['q'][60:]
        adm = me['admin']
        pl = []
        for pid, p in r['players'].items():
            d = dict(p['st'], pid=pid, nick=p['nick'], team=p['team'], k=p['k'], d=p['d'])
            if adm:
                d['ip'] = p['ip']
            pl.append(d)
        return self._send(200, {'players': pl, 'ev': q, 'admin': adm})

    def admin(self, data, ip):
        r = ROOMS.get(data.get('room'))
        me = r['players'].get(data.get('pid')) if r else None
        if not me or not me['admin'] or not is_admin(ip):
            return self._send(200, {'err': 'Нет прав администратора'})
        a = clean(data.get('a'), 20)
        if a == 'bans':
            return self._send(200, {'bans': BANS})
        if a == 'unban':
            BANS.pop(str(data.get('ip')), None)
            save_bans()
            return self._send(200, {'bans': BANS})
        if a == 'say':
            feed(r, '📢 ' + clean(data.get('text'), 120))
            return self._send(200, {'ok': 1})
        tg = data.get('to')
        targets = [(pid, p) for pid, p in r['players'].items() if pid != data.get('pid')] if tg == 'all' \
            else ([(tg, r['players'][tg])] if tg in r['players'] else [])
        if not targets:
            return self._send(200, {'err': 'Игрок не найден'})
        done = 0
        for pid, p in targets:
            if a in ('kill', 'freeze', 'unfreeze'):
                p['q'].append({'t': 'adm', 'a': a})
            elif a == 'give':
                p['q'].append({'t': 'adm', 'a': 'give', 'w': clean(data.get('w'), 20)})
            elif a == 'prank':
                p['q'].append({'t': 'adm', 'a': 'prank', 'k': clean(data.get('k'), 20)})
            elif a == 'tp':
                s = me['st']
                p['q'].append({'t': 'adm', 'a': 'tp', 'x': s['x'], 'y': s['y'], 'z': s['z']})
            elif a == 'tpme':   # телепортировать админа к игроку
                s = p['st']
                me['q'].append({'t': 'adm', 'a': 'tp', 'x': s['x'], 'y': s['y'], 'z': s['z']})
            elif a in ('kick', 'ban'):
                if p['admin']:
                    continue
                why = clean(data.get('why'), 60) or ('Забанен администратором' if a == 'ban' else 'Кикнут администратором')
                if a == 'ban':
                    BANS[p['ip']] = {'nick': p['nick'], 'time': time.strftime('%Y-%m-%d %H:%M'), 'why': why}
                    save_bans()
                KICKED[pid] = (why, time.time())
                r['players'].pop(pid, None)
                feed(r, '%s %s' % (p['nick'], 'забанен' if a == 'ban' else 'кикнут'))
            else:
                return self._send(200, {'err': 'Неизвестное действие'})
            done += 1
        return self._send(200, {'ok': done, 'bans': BANS})


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for i in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not i.startswith('127.'):
                ips.add(i)
    except Exception:
        pass
    return sorted(ips)


mimetypes.add_type('audio/mpeg', '.mp3')


def music_list():
    """Какие музыкальные файлы лежат рядом с игрой: menu.mp3 и N.mp3 (1.mp3, 2.mp3, 32.mp3 ...)."""
    tr = []
    try:
        for f in os.listdir(ROOT):
            n = f[:-4]
            if f.lower().endswith('.mp3') and n.isdigit():
                tr.append(int(n))
    except OSError:
        pass
    return {'menu': os.path.isfile(os.path.join(ROOT, 'menu.mp3')), 'tracks': sorted(tr)}


THREE_URLS = ('https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js',
              'https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js',
              'https://unpkg.com/three@0.128.0/build/three.min.js')


def ensure_three():
    """Скачивает three.min.js рядом с игрой (один раз), чтобы дальше работать без интернета."""
    fp = os.path.join(ROOT, 'three.min.js')
    if os.path.isfile(fp) and os.path.getsize(fp) > 100000:
        return
    try:
        from urllib.request import urlopen
    except ImportError:
        return
    for u in THREE_URLS:
        try:
            data = urlopen(u, timeout=15).read()
            if len(data) > 100000 and b'WebGLRenderer' in data:
                with open(fp, 'wb') as f:
                    f.write(data)
                print(' three.min.js скачан — игра теперь работает без интернета')
                return
        except Exception:
            continue
    print(' (три.js не скачан: нет интернета. Игра возьмёт его из сети в браузере.)')


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors='replace')
        except Exception:
            pass
    ap = argparse.ArgumentParser(description='Blood Arena multiplayer server')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--host', default='0.0.0.0')
    a = ap.parse_args()
    OWN_IPS.update(lan_ips())
    srv = ThreadingHTTPServer((a.host, a.port), H)
    srv.daemon_threads = True
    print('=' * 60)
    print(' Blood Arena — сервер запущен')
    print('  Вы (АДМИН) открываете:     http://localhost:%d' % a.port)
    for ip in lan_ips():
        print('  Для других устройств:      http://%s:%d' % (ip, a.port))
    print(' Админ-панель доступна тому, кто зашёл с ЭТОГО компьютера.')
    print(' Остановить: Ctrl+C')
    print('=' * 60)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nСервер остановлен')


if __name__ == '__main__':
    main()
