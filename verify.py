import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from app import IST, MENU, available, key
from qr_sheet import entries

def call(client, base, path, data=None, expected=200):
    body = None if data is None else json.dumps(data).encode()
    request = Request(base + '/api/' + path, body, {'Content-Type': 'application/json'})
    try:
        response = client.open(request, timeout=6)
    except HTTPError as error:
        response = error
    with response:
        payload = json.load(response)
        assert response.code == expected, (path, response.code, payload)
        return payload


def run(db, sheet):
    password = key()
    env = dict(os.environ, KATANI_STAFF_PASSWORD=password, KATANI_REVIEW_URL='')
    args = [sys.executable, 'app.py', '--port', '0', '--database', str(db)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env=env) as server:
        try:
            output = server.stdout.readline().strip()
            assert output.startswith('Katani demo listening'), output
            base = 'http://127.0.0.1:' + output.rsplit(':', 1)[1]
            guest = build_opener()
            other = build_opener()
            staff = build_opener(HTTPCookieProcessor(CookieJar()))
            def g(path, data=None, status=200):
                return call(guest, base, path, data, status)
            def o(path, data=None, status=200):
                return call(other, base, path, data, status)
            def s(path, data=None, status=200):
                return call(staff, base, 'staff/' + path, data, status)
            def action(name, table=None, status=200, **extra):
                return s('action', dict(action=name, table=table, **extra), status)

            qrs = entries(db, base)
            links = [url.removeprefix(base + '/t/') for _, url in qrs[:-1]]
            assert len(set(links)) == 10
            assert [g('table/' + token)['table'] for token in links] == list(range(1, 11))
            assert g('table/' + links[0])['review'] == ''
            for hour, allowed in [(14, False), (15, True), (21, True), (22, False)]:
                assert available(MENU['paneer-tikka'], datetime(2026, 12, 13, hour, tzinfo=IST)) == allowed
            assert len(MENU) == 116
            subprocess.run([sys.executable, 'qr_sheet.py', '--database', str(db), '--base-url', base,
                            '--output', str(sheet)], check=True)
            import cv2
            import numpy as np
            images = re.findall('data:image/png;base64,([^"]+)', sheet.read_text(encoding='utf8'))
            assert len(images) == 11
            for encoded, (_, expected) in zip(images, qrs, strict=True):
                raster = cv2.imdecode(np.frombuffer(base64.b64decode(encoded), dtype='uint8'), 0)
                actual, _, _ = cv2.QRCodeDetector().detectAndDecode(raster)
                assert actual == expected, (actual, expected)
            print('PASS: 116 menu entries, timed availability, all 11 printed images decoded, all 10 server table mappings')

            g('staff/board', status=401)
            g('staff/action', {'action': 'open', 'table': 1}, 401)
            s('login', {'password': 'incorrect'}, 401)
            s('login', {'password': password})
            action('open', 1)
            first = g('table/' + links[0])
            path = 'table/' + links[0]
            order = dict(visit=first['visit'], request_id=key(), lines=[
                dict(id='dal-makhni', quantity=2, note='Less spicy', price=1),
                dict(id='cheese-chilli', quantity=1, variant='Gravy', note='No onion')])
            assert g('table/' + links[1], order, 409)
            for item, note in [('veg-thali', 'No onion'), ('mineral-water', '')]:
                g(path, dict(visit=first['visit'], request_id=key(),
                             lines=[dict(id=item, quantity=1, note=note)]), 400)
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(call, client, base, path, order) for client in (guest, other)]
                receipts = [future.result()['receipt'] for future in futures]
            assert receipts[0] == receipts[1]
            second = o(path, dict(visit=first['visit'], request_id=key(),
                                  lines=[dict(id='veg-thali', quantity=1)]))['receipt']
            board = s('board')['tables'][0]
            assert board['total'] == 830 and len(board['orders']) == 2
            assert [line['note'] for line in board['orders'][0]['lines']] == ['Less spicy', 'No onion']
            assert board['orders'][0]['lines'][1]['variant'] == 'Gravy'
            assert g('receipt/' + second)['order']['lines'][0]['name'] == 'Veg Thali'
            assert g('receipt/' + key(), status=404)
            assert g('receipt/' + receipts[0])['bill'] is None
            action('close', visit=first['visit'], status=409)
            for entry in board['orders']:
                for step in range(3):
                    action('advance', order=entry['id'], step=step)
                    action('advance', order=entry['id'], step=step, status=409)
            assert o('receipt/' + second)['order']['status'] == 'Served'
            action('close', visit=first['visit'])
            assert g('wait')[0] == {'table': 1, 'state': 'occupied'}
            bill = g('receipt/' + second)['bill']
            assert len(bill['lines']) == 3 and bill['total'] == 830
            assert all('note' not in line for line in bill['lines'])
            g('receipt/' + second, {'action': 'feedback', 'rating': 1, 'message': 'Private test'})
            assert s('board')['feedback'][0]['message'] == 'Private test'
            assert g('staff/board', status=401)['error']
            action('available', 1)
            action('open', 1)
            assert g(path, order)['receipt'] == receipts[0]
            assert g(path, dict(order, request_id=key()), 409)
            assert g('receipt/' + second)['bill'] == bill
            print('PASS: two independent clients, concurrent retry, table isolation, server pricing, notes, status, bills, feedback and stale sitting')

            assert g('wait')[0] == {'table': 1, 'state': 'occupied'}
            g('wait', dict(table=1, party=2, request_id=key()), 409)
            action('soon', 1)
            assert g('wait')[0] == {'table': 1, 'state': 'soon'}
            open_visit = g(path)['visit']
            request = dict(table=1, party=3, request_id=key())
            def race(client, data):
                try:
                    return call(client, base, 'wait', data)['ref']
                except AssertionError as error:
                    assert error.args[0][1] == 409
                    return None
            with ThreadPoolExecutor(2) as pool:
                a = pool.submit(race, guest, request)
                b = pool.submit(race, other, dict(request, request_id=key()))
                results = [a.result(), b.result()]
            assert len([ref for ref in results if ref]) == 1
            ref = next(ref for ref in results if ref)
            assert g('wait')[0] == {'table': 1, 'state': 'held'}
            assert set(g('wait/' + ref)) == {'table', 'party', 'status', 'expires'}
            g('wait/' + ref[:12], status=404)
            action('approve', 1, ref=ref)
            assert g('wait/' + ref)['status'] == 'confirmed'
            action('seat', 1, ref=ref, status=409)
            action('available', 1, status=409)
            action('close', visit=open_visit)
            action('available', 1)
            action('open', 1, status=409)
            action('seat', 1, ref=ref)
            assert g('wait/' + ref)['status'] == 'seated'
            assert g(path)['visit'] != open_visit
            another = dict(table=2, party=4, request_id=key())
            ref = g('wait', another)['ref']
            assert g('wait', another)['ref'] == ref
            action('release', 2, ref=ref)
            assert g('wait/' + ref)['status'] == 'released'
            next_ref = o('wait', dict(another, request_id=key()))['ref']
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute('UPDATE reservations SET expires=? WHERE ref=?', (int(time()) - 1, next_ref))
            assert g('wait/' + next_ref)['status'] == 'expired'
            assert g('wait')[1] == {'table': 2, 'state': 'available'}
            action('approve', 2, ref=next_ref, status=409)
            assert g('wait', dict(another, request_id=key()))['ref'] != next_ref
            s('logout', {})
            s('board', status=401)
            print('PASS: entrance privacy, simultaneous contention, confirm, seat, release, expiry and staff sign-out')
        finally:
            server.terminate()
            server.wait(timeout=5)
    # A fresh server reads the same state and table tokens from SQLite.
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env=env) as restarted:
        try:
            base2 = 'http://127.0.0.1:' + restarted.stdout.readline().strip().rsplit(':', 1)[1]
            assert entries(db, base2)[0][1].endswith(links[0])
            assert call(guest, base2, 'receipt/' + second)['bill'] == bill
            assert call(guest, base2, 'table/' + links[0])['visit']
        finally:
            restarted.terminate()
            restarted.wait(timeout=5)
    print('PASS: table tokens, closed bill and current sitting survived server restart')


if __name__ == '__main__':
    with TemporaryDirectory() as folder:
        run(Path(folder) / 'verify.sqlite3', Path(folder) / 'verify.html')

