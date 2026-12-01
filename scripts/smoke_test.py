"""Test dymny działającej Kinoteki: żywotność, baza, logowanie i odczyt filmu.

Przykłady:
  python scripts/smoke_test.py http://127.0.0.1:8000 --register --wait 60
  SMOKE_USERNAME=... SMOKE_PASSWORD=... python scripts/smoke_test.py https://kinoteka.net.pl --login --wait 300

--register zakłada jednorazowe konto (do świeżej bazy w CI), --login używa istniejącego konta
z SMOKE_USERNAME i SMOKE_PASSWORD (do produkcji). Bez żadnej z flag sprawdza tylko /live, /health i stronę główną.
Używa wyłącznie biblioteki standardowej, więc działa na każdym runnerze bez instalacji.
"""

import argparse
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar


class Failure(Exception):
    pass


class Client:
    def __init__(self, base_url):
        if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
            raise Failure("Adres musi zaczynać się od http:// albo https://.")
        self.base = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.opener.addheaders = [("User-Agent", "kinoteka-smoke-test/1.0")]

    def request(self, path, data=None):
        """Zwraca (status, treść, adres końcowy). Błędy HTTP nie są wyjątkami, żeby sprawdzać status."""
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        url = self.base + path
        # Po HTTPS Flask-WTF wymaga nagłówka Referer z tego samego hosta, jak w przeglądarce.
        headers = {"Referer": url} if body is not None else {}
        request = urllib.request.Request(url, data=body, headers=headers)
        try:
            # Schemat adresu jest sprawdzany w __init__, więc file:// jest wykluczone.
            with self.opener.open(request, timeout=15) as response:  # nosec B310
                return response.status, response.read().decode("utf-8", "replace"), response.geturl()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", "replace"), url
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            return 0, str(error), url


def csrf_token(html):
    for tag in re.findall(r"<input[^>]*>", html):
        if 'name="csrf_token"' in tag:
            match = re.search(r'value="([^"]*)"', tag)
            if match:
                return match.group(1)
    raise Failure("Na stronie nie znaleziono tokenu CSRF.")


def step(message):
    print(f"[smoke] {message}", flush=True)


def expect(condition, message):
    if not condition:
        raise Failure(message)


def wait_until_ready(client, seconds):
    deadline = time.monotonic() + seconds
    while True:
        statuses = {path: client.request(path)[0] for path in ("/live", "/health")}
        if all(code == 200 for code in statuses.values()):
            step(f"/live i /health odpowiadają 200 ({statuses})")
            return
        if time.monotonic() >= deadline:
            raise Failure(f"Aplikacja nie jest gotowa po {seconds} s: {statuses}")
        time.sleep(5)


def register(client):
    suffix = secrets.token_hex(4)
    username, password = f"smoke_{suffix}", secrets.token_urlsafe(18)
    status, html, _ = client.request("/register")
    expect(status == 200, f"/register zwrócił {status}")
    status, html, _ = client.request(
        "/register",
        {
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
            "password2": password,
            "csrf_token": csrf_token(html),
        },
    )
    expect(status == 200 and "Konto założone" in html, f"Rejestracja nie powiodła się (status {status})")
    step("rejestracja konta testowego działa")
    return username, password


def login(client, username, password):
    status, html, _ = client.request("/login")
    expect(status == 200, f"/login zwrócił {status}")
    status, html, _ = client.request(
        "/login", {"username": username, "password": password, "csrf_token": csrf_token(html)}
    )
    expect(status == 200 and "Wyloguj" in html, f"Logowanie nie powiodło się (status {status})")
    step("logowanie działa")
    return html


def read_movie(client, index_html):
    match = re.search(r'href="(/movies/\d+)"', index_html)
    if not match:
        step("brak filmów w bazie, pomijam odczyt szczegółów")
        return
    status, _, _ = client.request(match.group(1))
    expect(status == 200, f"{match.group(1)} zwrócił {status}")
    step(f"odczyt filmu działa ({match.group(1)})")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url")
    parser.add_argument("--wait", type=int, default=0, help="ile sekund czekać na gotowość aplikacji")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--register", action="store_true", help="załóż konto testowe i zaloguj się")
    mode.add_argument("--login", action="store_true", help="zaloguj się kontem z SMOKE_USERNAME i SMOKE_PASSWORD")
    args = parser.parse_args()

    client = Client(args.url)
    wait_until_ready(client, args.wait)

    status, html, _ = client.request("/")
    expect(status == 200 and "Filmy" in html, f"Strona główna zwróciła {status} albo nie zawiera listy filmów")
    step("strona główna działa")

    credentials = None
    if args.register:
        credentials = register(client)
    elif args.login:
        username, password = os.environ.get("SMOKE_USERNAME"), os.environ.get("SMOKE_PASSWORD")
        expect(username and password, "Brak SMOKE_USERNAME lub SMOKE_PASSWORD w środowisku.")
        credentials = (username, password)

    if credentials:
        index_html = login(client, *credentials)
        read_movie(client, index_html)
        status, html, _ = client.request("/logout", {"csrf_token": csrf_token(index_html)})
        expect(status == 200 and "Wylogowano" in html, f"Wylogowanie nie powiodło się (status {status})")
        step("wylogowanie działa")

    step("OK")


if __name__ == "__main__":
    try:
        main()
    except Failure as error:
        print(f"[smoke] BŁĄD: {error}", file=sys.stderr)
        sys.exit(1)
