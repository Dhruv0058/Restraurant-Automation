"""Build a standalone print sheet using the tokens in the selected demo database."""
import argparse
from contextlib import closing
import base64
import html
import sqlite3
from urllib.parse import urlsplit

from app import ROOT

def entries(database, base):
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        tables = db.execute('SELECT number,token FROM tables ORDER BY number').fetchall()
    if [number for number, _ in tables] != list(range(1, 11)):
        raise ValueError('Expected tables 1 through 10 in the database.')
    return [(f'Table {number}', f'{base}/t/{token}') for number, token in tables] + [
        ('Entrance', f'{base}/wait')]


def png(link):
    import cv2
    matrix = cv2.QRCodeEncoder_create().encode(link)
    matrix = cv2.copyMakeBorder(matrix, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    raster = cv2.resize(matrix, None, fx=10, fy=10, interpolation=cv2.INTER_NEAREST)
    ok, encoded = cv2.imencode('.png', raster)
    if not ok:
        raise RuntimeError('QR image encoding failed.')
    return encoded.tobytes()


def main():
    import pathlib
    parser = argparse.ArgumentParser()
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--database', type=pathlib.Path, default=ROOT / 'data' / 'katani.sqlite3')
    parser.add_argument('--output', type=pathlib.Path, default=ROOT / 'Katani-QR-Sheet.html')
    args = parser.parse_args()
    base = args.base_url.rstrip('/')
    parsed = urlsplit(base)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.path
            or parsed.query or parsed.fragment or parsed.username):
        parser.error('Use a base origin such as http://192.168.1.10:8765 or https://order.example.com')
    print_label = 'Temporary local demo' if parsed.scheme == 'http' else 'Dine-in ordering'
    cards = []
    for label, link in entries(args.database.resolve(), base):
        image = base64.b64encode(png(link)).decode()
        instruction = 'Scan to see tables and request a seat' if label == 'Entrance' else 'Scan to order at this table'
        cards.append(f'<article><h2>{label}</h2><a href="{html.escape(link, quote=True)}">'
                     f'<img src="data:image/png;base64,{image}" alt="{label} QR code"></a>'
                     f'<p>{instruction}</p><small>{html.escape(parsed.netloc)}</small></article>')
    args.output.write_text(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>Katani · Printable QR cards</title>
<style>
@page {{ size: A4; margin: 12mm }}
* {{ box-sizing: border-box }}
body {{ font: 16px system-ui,-apple-system,sans-serif; max-width: 880px; margin: 1rem auto; padding: 1.2rem; background: #EAE4D3; color: #1F2421 }}
h1 {{ margin: 0; font: italic 500 30px Georgia,"Times New Roman",serif; color: #1F2421 }}
header p {{ margin: .25rem 0 1.2rem; color: #5C6460; font-style: italic }}
main {{ display: grid; grid-template-columns: repeat(3,1fr); gap: 4mm }}
article {{ break-inside: avoid; text-align: center; background: #FAF9F6; border: 1px solid rgba(31,36,33,.14); border-radius: 12px; padding: 4mm; box-shadow: 0 4px 14px rgba(31,36,33,.05) }}
h2 {{ margin: 0 0 2.5mm; font: italic 500 20px Georgia,"Times New Roman",serif; color: #1F2421 }}
img {{ width: 42mm; height: 42mm; display: block; margin: auto; image-rendering: pixelated; background: #FFFFFF; padding: 2mm; border-radius: 6px }}
p {{ margin: 2.5mm 0 0; font-size: 12px; color: #1F2421; font-weight: 500 }}
small {{ margin: 0; font-size: 11px; color: #5C6460 }}
@media screen and (max-width: 650px) {{ main {{ grid-template-columns: repeat(auto-fit,minmax(145px,1fr)) }} }}
@media print {{ body {{ margin: 0; padding: 0 }} }}
</style>
<header><h1>Katani Vaishno Dhaba</h1><p>Nabha · {print_label} · Use your camera to scan</p></header>
<main>{''.join(cards)}</main></html>""", encoding='utf-8')
    print(f'Wrote 11 QR cards to {args.output}')


if __name__ == '__main__':
    main()

