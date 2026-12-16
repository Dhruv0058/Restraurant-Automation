"""Desktop application launcher for Katani Vaishno Dhaba."""
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
URL = 'http://127.0.0.1:8765/staff'


def find_browser():
    candidates = [
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return None


def main():
    server = subprocess.Popen(
        [sys.executable, str(ROOT / 'app.py'), '--host', '0.0.0.0'],
        cwd=str(ROOT),
    )
    for _ in range(30):
        try:
            urllib.request.urlopen('http://127.0.0.1:8765/wait', timeout=1)
            break
        except Exception:
            time.sleep(0.3)

    browser = find_browser()
    if browser:
        app_proc = subprocess.Popen([browser, f'--app={URL}', '--window-size=1280,820'])
        app_proc.wait()
        server.terminate()
    else:
        webbrowser.open(URL)
        server.wait()


if __name__ == '__main__':
    main()
