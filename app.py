import argparse
from ipaddress import IPv4Address, IPv4Network
from threading import Lock

HISTORY_LOCK = Lock()
LOCAL_STAFF_PASSWORD = "Katani@123"
from contextlib import closing
import csv
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
IST = timezone(timedelta(hours=5, minutes=30))
STEPS = ['Received', 'Preparing', 'Ready', 'Served']
MENU = {}
for line in (ROOT / 'menu.txt').read_text(encoding='utf-8').splitlines():
    if not line.strip():
        continue
    if line.startswith('['):
        category = line[1:-1]
        continue
    name, price, variants, details = (line.split('|') + ['', ''])[:4]
    item_id = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    assert item_id not in MENU
    MENU[item_id] = dict(id=item_id, category=category, name=name,
                         price=None if price == 'MRP' else int(price),
                         variants=variants.split(',') if variants else [], details=details)


def connect():
    db = sqlite3.connect(CONFIG.database)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize():
    with closing(connect()) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS tables (number INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS visits (
            id TEXT PRIMARY KEY, table_no INTEGER NOT NULL REFERENCES tables(number),
            opened TEXT NOT NULL, closed TEXT);
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_visit ON visits(table_no) WHERE closed IS NULL;
        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY, visit TEXT NOT NULL REFERENCES visits(id), request_id TEXT NOT NULL,
            signature TEXT NOT NULL, receipt TEXT UNIQUE NOT NULL, status INTEGER NOT NULL DEFAULT 0,
            created TEXT NOT NULL, lines TEXT NOT NULL, total INTEGER NOT NULL,
            customer_name TEXT NOT NULL DEFAULT '', customer_phone TEXT NOT NULL DEFAULT '',
            UNIQUE(visit, request_id));
        CREATE TABLE IF NOT EXISTS feedback (
            order_id TEXT PRIMARY KEY REFERENCES orders(id), rating INTEGER, message TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS floor (
            table_no INTEGER PRIMARY KEY REFERENCES tables(number),
            state TEXT NOT NULL CHECK(state IN ('available','occupied','soon')));
        CREATE TABLE IF NOT EXISTS reservations (
            ref TEXT PRIMARY KEY, table_no INTEGER NOT NULL REFERENCES tables(number),
            party INTEGER NOT NULL, status TEXT NOT NULL, expires INTEGER NOT NULL,
            request_id TEXT UNIQUE NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_table_hold ON reservations(table_no)
            WHERE status IN ('requested','confirmed');
        """)
        columns = {row['name'] for row in db.execute('PRAGMA table_info(orders)')}
        for column in ('customer_name', 'customer_phone'):
            if column not in columns:
                db.execute(f"ALTER TABLE orders ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        for number in range(1, 11):
            tok = hashlib.sha256(f'katani-nabha-table-{number}'.encode()).hexdigest()[:24]
            db.execute('INSERT OR IGNORE INTO tables VALUES (?,?)', (number, tok))
            db.execute("""INSERT OR IGNORE INTO floor VALUES (?,COALESCE(
                (SELECT 'occupied' FROM visits WHERE table_no=? AND closed IS NULL),'available'))""",
                       (number, number))


def key():
    return secrets.token_urlsafe(18)


def now():
    return datetime.now(IST).isoformat(timespec='seconds')


def available(item, at=None):
    hour = (at or datetime.now(IST)).hour
    return item['price'] is not None and (
        item['category'] != 'Tandoori Snacks' or 15 <= hour < 22)


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def find(db, sql, params, message, status=404):
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise RequestError(message, status)
    return row


def order_lines(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 50:
        raise RequestError('Choose between 1 and 50 order lines.')
    lines = []
    for line in raw:
        if not isinstance(line, dict):
            raise RequestError('Invalid order line.')
        item_id, quantity = line.get('id'), line.get('quantity')
        variant, note = line.get('variant', ''), line.get('note', '')
        if not isinstance(item_id, str) or item_id not in MENU:
            raise RequestError('An item is missing from the menu.')
        item = MENU[item_id]
        if not available(item) or item_id in SOLD_OUT:
            raise RequestError(f"{item['name']} is currently unavailable.")
        if type(quantity) is not int or not 1 <= quantity <= 20:
            raise RequestError('Each quantity must be between 1 and 20.')
        if variant not in (item['variants'] or ['']):
            raise RequestError(f"Choose a valid option for {item['name']}.")
        if not isinstance(note, str) or len(note) > 160:
            raise RequestError('Keep each kitchen note to 160 characters.')
        if item_id == 'veg-thali' and note.strip():
            raise RequestError('Veg Thali has no customisation.')
        lines.append(dict(name=item['name'], price=item['price'], quantity=quantity,
                          variant=variant, note=note.strip(), available=True))
    return lines


def expire(db):
    db.execute("""UPDATE reservations SET status='expired'
        WHERE status IN ('requested','confirmed') AND expires<=?""", (int(time()),))


def hold(db, table):
    return db.execute("""SELECT ref,party,status,expires FROM reservations
        WHERE table_no=? AND status IN ('requested','confirmed') AND expires>?""",
                      (table, int(time()))).fetchone()


def reserve(db, data):
    table, party, request_id = data.get('table'), data.get('party'), data.get('request_id')
    if (type(table) is not int or not 1 <= table <= 10 or type(party) is not int
            or not 1 <= party <= 99 or not isinstance(request_id, str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{22,64}', request_id)):
        raise RequestError('Choose a table and enter a party size from 1 to 99.')
    prior = db.execute('SELECT * FROM reservations WHERE request_id=?', (request_id,)).fetchone()
    if prior:
        if prior['table_no'] != table or prior['party'] != party:
            raise RequestError('Retry the original table and party size.', 409)
        return {'ref': prior['ref']}
    expire(db)
    state = db.execute('SELECT state FROM floor WHERE table_no=?', (table,)).fetchone()[0]
    if state == 'occupied' or hold(db, table):
        raise RequestError('That table is no longer accepting requests. Check the table list.', 409)
    ref = key()
    db.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?)',
               (ref, table, party, 'requested', int(time()) + 600, request_id))
    db.commit()
    return {'ref': ref}


def export_order_history(db):
    # Serialize snapshots so overlapping staff and guest requests cannot overwrite a newer export.
    with HISTORY_LOCK:
        try:
            write_order_history(db)
        except (OSError, sqlite3.Error):
            print('CSV export failed. Orders remain in SQLite.', file=sys.stderr)


def write_order_history(db):
    rows = db.execute("""SELECT v.id AS visit_id, v.table_no, v.closed,
        o.created, o.status, o.lines, o.total, o.customer_name, o.customer_phone
        FROM orders o JOIN visits v ON o.visit = v.id ORDER BY o.rowid ASC""").fetchall()
    grouped = {}
    for r in rows:
        vid = r['visit_id']
        lines = json.loads(r['lines'])
        items = [f"{l['quantity']}x {l['name']}" + (f" ({l['variant']})" if l.get('variant') else '')
                 for l in lines if l.get('available', True)]
        if vid not in grouped:
            try:
                dt = datetime.fromisoformat(r['created']).astimezone(IST).strftime('%d-%m-%Y %I:%M %p IST')
            except Exception:
                dt = r['created']
            grouped[vid] = {
                'name': r['customer_name'] or 'Guest',
                'phone': r['customer_phone'] or '-',
                'items': items,
                'total': r['total'],
                'table': f"Table {r['table_no']}",
                'status': 'Closed' if r['closed'] else STEPS[r['status']],
                'created': dt,
            }
        else:
            grouped[vid]['items'].extend(items)
            grouped[vid]['total'] += r['total']
            if not grouped[vid]['name'] or grouped[vid]['name'] == 'Guest':
                grouped[vid]['name'] = r['customer_name'] or 'Guest'
            if grouped[vid]['phone'] == '-' and r['customer_phone']:
                grouped[vid]['phone'] = r['customer_phone']
            grouped[vid]['status'] = 'Closed' if r['closed'] else STEPS[r['status']]

    path = ROOT.parent / 'OrderHistory' / 'order_history.csv'
    path.parent.mkdir(parents=True, exist_ok=True)
    data_rows = list(reversed(list(grouped.values())))
    for target in (path, path.with_name('order_history_pending.csv')):
        try:
            temporary = target.with_suffix('.tmp')
            with open(temporary, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(['Name', 'Contact', 'Order', 'Bill', 'Table', 'Status', 'Created (IST)'])
                for g in data_rows:
                    writer.writerow([g['name'], g['phone'], '; '.join(g['items']), f"₹{g['total']}",
                                     g['table'], g['status'], g['created']])
            temporary.replace(target)
            return
        except PermissionError:
            continue
    raise PermissionError('Both order history CSV paths are locked.')


def order_view(row):
    return dict(id=row['id'], status=STEPS[row['status']], step=row['status'],
                created=row['created'], lines=json.loads(row['lines']), total=row['total'])


LOGIN_ATTEMPTS = {}
POST_RATE = {}
WAITER_CALLS = {}
SOLD_OUT = set()
STAFF_SESSIONS = {}

def check_rate(bucket, ip, limit, window):
    now_t = time()
    hits = [t for t in bucket.get(ip, []) if now_t - t < window]
    if len(hits) >= limit:
        bucket[ip] = hits
        return False
    hits.append(now_t)
    bucket[ip] = hits
    return True

def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

ALLOWED_ZONES = [
    (30.3690627, 76.1575035, 25.0),
    (30.5161, 76.6598, 600.0),
]
if os.getenv('KATANI_TEST_LAT') and os.getenv('KATANI_TEST_LON'):
    ALLOWED_ZONES.append((float(os.getenv('KATANI_TEST_LAT')), float(os.getenv('KATANI_TEST_LON')), 50.0))

def check_geofence(lat, lon, accuracy=None, gps_ts=None):
    if os.getenv('KATANI_GEOFENCE') == '0':
        return True
    if lat is None or lon is None:
        return False
    if accuracy is not None and float(accuracy) > 250.0:
        return False
    if gps_ts is not None and abs(time() * 1000 - float(gps_ts)) > 300000:
        return False
    return any(haversine_m(float(lat), float(lon), zlat, zlon) <= rad for zlat, zlon, rad in ALLOWED_ZONES)

def check_ip_clean(ip):
    key = os.getenv('PROXYCHECK_API_KEY', '').strip()
    if not key or ip.startswith(('127.', '10.', '192.168.', '::1')):
        return True
    try:
        url = f'https://proxycheck.io/v2/{ip}?key={key}&vpn=1'
        with urllib.request.urlopen(url, timeout=2) as r:
            res = json.loads(r.read().decode())
            if res.get(ip, {}).get('proxy') == 'yes':
                return False
    except Exception:
        pass
    return True
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

class App(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Table and receipt keys occur in URLs.
        pass

    def reply(self, data, status=200, content_type='application/json', headers=(), cache='no-store'):
        if isinstance(data, (dict, list)):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', cache)
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        if self.headers.get_content_type() != 'application/json':
            raise RequestError('Send JSON.', 415)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 32768:
                raise RequestError('Request size is invalid.', 413)
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeError):
            raise RequestError('Invalid request data.') from None

    def session_signature(self, expiry):
        secret = CONFIG.staff_password.encode()
        return hmac.new(secret, ('katani-staff:' + expiry).encode(), hashlib.sha256).hexdigest()

    def staff(self):
        jar = SimpleCookie(self.headers.get('Cookie', ''))
        cookie = jar.get('katani_staff')
        expiry, _, signature = cookie.value.partition('.') if cookie else ('', '', '')
        if (not expiry.isascii() or not expiry.isdecimal() or len(expiry) > 12 or
                int(expiry) < time() or not hmac.compare_digest(signature, self.session_signature(expiry))):
            raise RequestError('Sign in to the kitchen.', 401)

    def table(self, db, token):
        return find(db, 'SELECT number FROM tables WHERE token=?', (token,),
                    'Table link not found. Scan the QR on your table.')[0]

    def receipt(self, db, token):
        return find(db, 'SELECT * FROM orders WHERE receipt=?', (token,), 'Receipt link not found.')

    def route(self):
        path = urlsplit(self.path).path
        is_post = self.command == 'POST'
        parts = path.strip('/').split('/')
        peer = IPv4Address(self.client_address[0])
        if CONFIG.guest_network and not (peer.is_loopback or peer in CONFIG.guest_network):
            raise RequestError('Join the same Wi-Fi network as the restaurant PC.', 403)
        if CONFIG.local_staff_only and not peer.is_loopback:
            if path.rstrip('/') == '/staff' or parts[:2] == ['api', 'staff']:
                raise RequestError('Staff sign-in is available on the restaurant PC.', 403)
        if not is_post and not path.startswith('/api/'):
            files = {'/': ('index.html', 'text/html'), '/staff': ('index.html', 'text/html'), '/wait': ('index.html', 'text/html'),
                     '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
            if path in ('/forDesktop.jpg', '/forPhone.jpg'):
                return self.reply((ROOT / path[1:]).read_bytes(), content_type='image/jpeg',
                                  cache='public, max-age=3600')
            if len(parts) == 2 and parts[0] == 'sounds' and re.fullmatch(r'(chime|waiter-chime|(?:table|waiter)-(?:10|[1-9]))\.mp3', parts[1]):
                return self.reply((ROOT / 'sounds' / parts[1]).read_bytes(), content_type='audio/mpeg')
            if len(parts) == 2 and parts[0] in ('t', 'r', 'wait'):
                path = '/'
            if path in files:
                filename, content_type = files[path]
                return self.reply((ROOT / filename).read_bytes(), content_type=content_type + '; charset=utf-8',
                                  headers=(('Cache-Control', 'no-store'),))
        with closing(connect()) as db, db:
            if is_post:
                data = self.body()
                db.execute('BEGIN IMMEDIATE')
            if parts == ['api', 'check-location'] and is_post:
                ip = self.client_address[0]
                if not check_rate(POST_RATE, ip, 30, 60):
                    raise RequestError('Too many location checks. Slow down.', 429)
                if not check_ip_clean(ip):
                    raise RequestError('Please turn off your VPN or Proxy to place an order.', 403)
                if not check_geofence(data.get('lat'), data.get('lon'), data.get('accuracy'), data.get('gps_ts')):
                    raise RequestError('Orders can only be placed inside Katani Vaishno Dhaba.', 403)
                return self.reply({'allowed': True})
            if parts == ['api', 'call-waiter'] and is_post:
                if not check_rate(POST_RATE, self.client_address[0], 10, 60):
                    raise RequestError('Waiter already notified. Please wait a moment.', 429)
                t = data.get('table')
                if type(t) is not int or not 1 <= t <= 10:
                    raise RequestError('Invalid table.')
                WAITER_CALLS[t] = now()
                return self.reply({'called': True})
            if parts == ['api', 'wait']:
                if is_post:
                    if not check_rate(POST_RATE, self.client_address[0], 60, 60):
                        raise RequestError('Too many requests. Slow down.', 429)
                    return self.reply(reserve(db, data))
                rows = db.execute('SELECT * FROM floor ORDER BY table_no').fetchall()
                return self.reply([dict(table=row['table_no'],
                                        state='held' if hold(db, row['table_no']) else row['state'])
                                   for row in rows])
            if len(parts) == 3 and parts[:2] == ['api', 'wait'] and not is_post:
                row = find(db, 'SELECT * FROM reservations WHERE ref=?', (parts[2],),
                           'Reservation reference was not found.')
                status = row['status']
                if status in ('requested', 'confirmed') and row['expires'] <= time():
                    status = 'expired'
                return self.reply(dict(table=row['table_no'], party=row['party'],
                                       status=status, expires=row['expires']))
            if parts[:2] == ['api', 'staff']:
                return self.staff_api(db, parts[2:], data if is_post else None)
            if len(parts) == 3 and parts[:2] == ['api', 'table']:
                table = self.table(db, parts[2])
                if is_post:
                    result = self.submit(db, table, data)
                else:
                    visit = db.execute('SELECT id FROM visits WHERE table_no=? AND closed IS NULL',
                                       (table,)).fetchone()
                    result = dict(table=table, visit=visit['id'] if visit else None,
                                  review=CONFIG.review_url,
                                  menu=[dict(item, available=available(item)) for item in MENU.values()])
                return self.reply(result)
            if len(parts) == 3 and parts[:2] == ['api', 'receipt']:
                order = self.receipt(db, parts[2])
                return self.reply(self.receipt_api(db, order, data if is_post else None))
        raise RequestError('Page not found.', 404)

    def submit(self, db, table, data):
        visit_id, request_id = data.get('visit'), data.get('request_id')
        if not isinstance(visit_id, str) or not isinstance(request_id, str) or not re.fullmatch(
                r'[A-Za-z0-9_-]{22,64}', request_id):
            raise RequestError('Refresh the menu and try again.')
        visit = find(db, 'SELECT * FROM visits WHERE id=? AND table_no=?', (visit_id, table),
                     'This sitting has changed. Reload the menu.', 409)
        raw = data.get('lines')
        signature = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
        prior = db.execute('SELECT signature, receipt FROM orders WHERE visit=? AND request_id=?',
                           (visit_id, request_id)).fetchone()
        if prior:
            if prior['signature'] != signature:
                raise RequestError('This request already has an order. Retry the original order.', 409)
            return {'receipt': prior['receipt']}
        if visit['closed']:
            raise RequestError('This bill is closed. Ask staff to open a new sitting.', 409)
        lines = order_lines(raw)
        receipt = key()
        if not check_ip_clean(self.client_address[0]):
            raise RequestError('Please turn off your VPN or Proxy to place an order.', 403)
        if not check_geofence(data.get('lat'), data.get('lon'), data.get('accuracy'), data.get('gps_ts')):
            raise RequestError('Orders can only be placed inside Katani Vaishno Dhaba.', 403)
        cname = str(data.get('customer_name', '')).strip()[:80]
        cphone = str(data.get('customer_phone', '')).strip()[:20]
        if cphone and not re.fullmatch(r'(?:\+?91)?[6-9]\d{9}', re.sub(r'[\s-]', '', cphone)):
            raise RequestError('Enter a valid 10-digit mobile number.')
        db.execute("""INSERT INTO orders (id, visit, request_id, signature, receipt, created, lines, total, customer_name, customer_phone)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (key(), visit_id, request_id, signature, receipt, now(), json.dumps(lines),
                    sum(line['price'] * line['quantity'] for line in lines), cname, cphone))
        db.commit()
        export_order_history(db)
        return {'receipt': receipt}

    def receipt_api(self, db, order, data):
        visit = find(db, 'SELECT * FROM visits WHERE id=?', (order['visit'],), 'Sitting not found.')
        if data is not None:
            action = data.get('action')
            if action == 'feedback':
                rating, message = data.get('rating'), data.get('message', '')
                if type(rating) is not int or not 1 <= rating <= 5 or not isinstance(message, str) or len(message) > 600:
                    raise RequestError('Choose a rating and keep your note within 600 characters.')
                db.execute('INSERT OR IGNORE INTO feedback VALUES (?,?,?,?)',
                           (order['id'], rating, message.strip(), now()))
            else:
                raise RequestError('Unknown receipt action.')
            db.commit()
            return {'saved': True}
        rows = db.execute('SELECT lines,total FROM orders WHERE visit=? ORDER BY rowid', (visit['id'],)).fetchall()
        bill = None
        if visit['closed']:
            # A shared table bill contains item totals only. Kitchen notes stay with the ordering device.
            bill = dict(closed=visit['closed'], total=sum(row['total'] for row in rows),
                        lines=[{k: v for k, v in line.items() if k != 'note'}
                               for row in rows for line in json.loads(row['lines'])])
        table_row = db.execute('SELECT token FROM tables WHERE number=?', (visit['table_no'],)).fetchone()
        return dict(table=visit['table_no'], table_token=table_row['token'] if table_row else '',
                    order=order_view(order), bill=bill, review=CONFIG.review_url,
                    feedback=bool(db.execute('SELECT 1 FROM feedback WHERE order_id=?', (order['id'],)).fetchone()))

    def staff_api(self, db, parts, data):
        if parts == ['login'] and data is not None:
            ip = self.client_address[0]
            if not check_rate(LOGIN_ATTEMPTS, ip, 10, 300):
                raise RequestError('Too many login attempts. Wait 5 minutes.', 429)
            password = data.get('password')
            if not isinstance(password, str) or not hmac.compare_digest(password.encode(), CONFIG.staff_password.encode()):
                raise RequestError('Staff password does not match.', 401)
            expiry = str(int(time()) + 2 * 3600)
            cookie = f'katani_staff={expiry}.{self.session_signature(expiry)}; Path=/; HttpOnly; SameSite=Strict'
            return self.reply({'signed_in': True}, headers=[('Set-Cookie', cookie)])
        self.staff()
        if parts == ['logout'] and data is not None:
            return self.reply({}, headers=[('Set-Cookie', 'katani_staff=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict')])
        if parts == ['history'] and data is None:
            export_order_history(db)
            csv_path = ROOT.parent / 'OrderHistory' / 'order_history.csv'
            return self.reply(csv_path.read_bytes(), content_type='text/csv; charset=utf-8-sig',
                              headers=(('Content-Disposition', 'attachment; filename="order_history.csv"'),))
        if parts == ['board'] and data is None:
            tables = []
            for row in db.execute('SELECT number FROM tables ORDER BY number'):
                table = row['number']
                visit = db.execute('SELECT * FROM visits WHERE table_no=? ORDER BY rowid DESC LIMIT 1',
                                   (table,)).fetchone()
                orders = db.execute('SELECT * FROM orders WHERE visit=? ORDER BY rowid',
                                    (visit['id'],)).fetchall() if visit else []
                tables.append(dict(number=table, visit=visit['id'] if visit else None,
                                   closed=visit['closed'] if visit else None,
                                   orders=[order_view(row) for row in orders],
                                   total=sum(row['total'] for row in orders),
                                   state=db.execute('SELECT state FROM floor WHERE table_no=?',
                                                    (table,)).fetchone()[0],
                                   reservation=dict(active) if (active := hold(db, table)) else None))
            feedback = db.execute("""SELECT f.rating,f.message,f.created,v.table_no FROM feedback f
                JOIN orders o ON f.order_id=o.id JOIN visits v ON o.visit=v.id
                ORDER BY f.rowid DESC LIMIT 100""").fetchall()
            return self.reply(dict(tables=tables, feedback=[dict(row) for row in feedback],
                                   waiter_calls=WAITER_CALLS, sold_out=sorted(SOLD_OUT),
                                   dishes=[dict(id=i['id'], name=i['name']) for i in MENU.values() if i['price'] is not None]))
        if parts == ['action'] and data is not None:
            action = data.get('action')
            if action in ('open', 'soon', 'available', 'approve', 'release', 'seat'):
                self.floor_action(db, action, data)
            elif action == 'advance':
                order = data.get('order')
                step = data.get('step')
                avail = data.get('available')
                if not isinstance(order, str) or type(step) is not int or not 0 <= step < len(STEPS) - 1:
                    raise RequestError('Invalid order transition.')
                row = db.execute("""SELECT lines, total FROM orders WHERE id=? AND status=?
                    AND visit IN (SELECT id FROM visits WHERE closed IS NULL)""", (order, step)).fetchone()
                if not row:
                    raise RequestError('Order has already changed. Refresh the board.', 409)
                if avail is not None:
                    lines = json.loads(row['lines'])
                    if not isinstance(avail, list) or len(avail) != len(lines) or not all(isinstance(x, bool) for x in avail):
                        raise RequestError('Invalid item availability list.')
                    for i, flag in enumerate(avail):
                        lines[i]['available'] = flag
                    new_total = sum(line['price'] * line['quantity'] for line in lines if line.get('available', True))
                    db.execute("UPDATE orders SET status=status+1, lines=?, total=? WHERE id=?",
                               (json.dumps(lines), new_total, order))
                else:
                    db.execute("UPDATE orders SET status=status+1 WHERE id=?", (order,))
                export_order_history(db)
            elif action == 'dismiss_waiter':
                t = data.get('table')
                WAITER_CALLS.pop(t, None)
            elif action == 'toggle_dish':
                did = data.get('id')
                if did in SOLD_OUT:
                    SOLD_OUT.remove(did)
                elif did in MENU:
                    SOLD_OUT.add(did)
            elif action == 'move_table':
                ft, tt = data.get('from_table'), data.get('to_table')
                if type(ft) is not int or type(tt) is not int or ft == tt or not 1 <= tt <= 10:
                    raise RequestError('Choose a valid target table.')
                if db.execute('SELECT state FROM floor WHERE table_no=?', (tt,)).fetchone()[0] != 'available':
                    raise RequestError('Target table must be available.', 409)
                v = db.execute('SELECT id FROM visits WHERE table_no=? AND closed IS NULL', (ft,)).fetchone()
                if not v:
                    raise RequestError('Source table has no open sitting.', 409)
                db.execute('UPDATE visits SET table_no=? WHERE id=?', (tt, v['id']))
                db.execute("UPDATE floor SET state='available' WHERE table_no=?", (ft,))
                db.execute("UPDATE floor SET state='occupied' WHERE table_no=?", (tt,))
                export_order_history(db)
            elif action == 'close':
                visit = data.get('visit')
                if not isinstance(visit, str):
                    raise RequestError('Invalid sitting.')
                unfinished = db.execute('SELECT 1 FROM orders WHERE visit=? AND status<3', (visit,)).fetchone()
                if unfinished:
                    raise RequestError('Mark all orders served before closing the bill.', 409)
                changed = db.execute('UPDATE visits SET closed=? WHERE id=? AND closed IS NULL',
                                     (now(), visit)).rowcount
                if not changed:
                    raise RequestError('This bill is already closed.', 409)
            else:
                raise RequestError('Unknown staff action.')
            db.commit()
            return self.reply({'saved': True})
        raise RequestError('Staff page not found.', 404)

    def floor_action(self, db, action, data):
        table = data.get('table')
        if type(table) is not int or not 1 <= table <= 10:
            raise RequestError('Choose a table from 1 to 10.')
        expire(db)
        state = db.execute('SELECT state FROM floor WHERE table_no=?', (table,)).fetchone()[0]
        active = hold(db, table)
        if action in ('approve', 'release', 'seat'):
            if not active or active['ref'] != data.get('ref'):
                raise RequestError('This reservation changed or expired.', 409)
            if action == 'approve':
                if active['status'] != 'requested':
                    raise RequestError('Reservation is already confirmed.', 409)
                db.execute("UPDATE reservations SET status='confirmed',expires=? WHERE ref=?",
                           (int(time()) + 900, active['ref']))
                return
            if action == 'release':
                db.execute("UPDATE reservations SET status='released' WHERE ref=?", (active['ref'],))
                return
            if active['status'] != 'confirmed' or state != 'available':
                raise RequestError('Confirm the request and mark the table available before seating.', 409)
            db.execute("UPDATE reservations SET status='seated' WHERE ref=?", (active['ref'],))
        if action in ('open', 'seat'):
            if state != 'available' or (action == 'open' and active):
                raise RequestError('Clear the table or resolve its reservation before opening.', 409)
            db.execute('INSERT INTO visits VALUES (?,?,?,NULL)', (key(), table, now()))
            state = 'occupied'
        elif action == 'soon':
            if state != 'occupied':
                raise RequestError('Only occupied tables can be marked freeing soon.', 409)
            state = 'soon'
        elif action == 'available':
            if db.execute('SELECT 1 FROM visits WHERE table_no=? AND closed IS NULL', (table,)).fetchone():
                raise RequestError('Close the demo bill before marking the table available.', 409)
            state = 'available'
        db.execute('UPDATE floor SET state=? WHERE table_no=?', (state, table))

    def dispatch(self):
        try:
            self.route()
        except RequestError as error:
            self.reply({'error': str(error)}, error.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            import traceback
            traceback.print_exc(file=sys.stderr)
            self.reply({'error': 'Server error. Try again.'}, HTTPStatus.INTERNAL_SERVER_ERROR)

    do_GET = do_POST = dispatch


class KataniServer(ThreadingHTTPServer):
    request_queue_size = 128


def main():
    global CONFIG
    parser = argparse.ArgumentParser(description='Katani local dine-in demo')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--database', type=Path, default=ROOT / 'data' / 'katani.sqlite3')
    parser.add_argument('--review-url', default=os.getenv('KATANI_REVIEW_URL', ''))
    parser.add_argument('--guest-network', type=IPv4Network,
                        help='Allow guest requests from this local IPv4 subnet and this PC.')
    args = CONFIG = parser.parse_args()
    review = urlsplit(args.review_url)
    if args.review_url and (review.scheme != 'https' or review.hostname not in
                            ('google.com', 'www.google.com', 'maps.app.goo.gl', 'g.page')):
        parser.error('Use the verified HTTPS Google review link for the Nabha branch.')
    configured = os.getenv('KATANI_STAFF_PASSWORD')
    if configured and (len(configured) < 14 or configured == LOCAL_STAFF_PASSWORD):
        parser.error('Use a private staff password of at least 14 characters for the environment override.')
    if not configured and args.host != '127.0.0.1' and (
            not args.guest_network or not args.guest_network.is_private or args.guest_network.prefixlen < 16):
        parser.error('Set a private guest subnet or configure a private staff password.')
    args.local_staff_only = not configured
    args.staff_password = configured or LOCAL_STAFF_PASSWORD
    args.database.parent.mkdir(parents=True, exist_ok=True)
    initialize()
    with KataniServer((args.host, args.port), App) as server:
        print(f'Katani demo listening on {args.host}:{server.server_port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()

