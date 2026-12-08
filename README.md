# BSIAW grupa 4

Demo test

Projekt zespołowy na laboratorium **Bezpieczeństwo serwerów i aplikacji Web** (PWr, semestr zimowy 2026/27, grupa 2, środa).

Prosta aplikacja webowa z logowaniem, interakcją użytkowników i bazą danych, którą w kolejnych laboratoriach wdrażamy w chmurze publicznej, zabezpieczamy i testujemy.

## Technologie

![Python](https://img.shields.io/badge/Python-3776AB?style=flat&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?style=flat&logo=flask&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat&logo=postgresql&logoColor=white)
![HTML5](https://img.shields.io/badge/HTML5-E34F26?style=flat&logo=html5&logoColor=white)
![CSS3](https://img.shields.io/badge/CSS3-1572B6?style=flat&logo=css3&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat&logo=javascript&logoColor=black)

| Warstwa | Technologia |
|---|---|
| Backend | Python, Flask |
| Baza danych | PostgreSQL |
| Frontend | HTML, CSS, JavaScript |

## Aplikacja: Kinoteka

Serwis z recenzjami filmów. Widoki używają HTML i wspólnego arkusza CSS.

- rejestracja, logowanie, wylogowanie, profil użytkownika
- filmy: lista z wyszukiwarką, dodawanie z plakatem, usuwanie (autor lub admin)
- recenzje z oceną 1-10 (jedna na film na osobę), edycja przez autora
- komentarze pod recenzjami
- panel admina: blokowanie i odblokowywanie kont (pod ukrytym adresem, patrz niżej)

### Struktura

```
app/
  __init__.py     fabryka aplikacji, obsługa błędów, komenda create-admin
  config.py       konfiguracja ze zmiennych środowiskowych
  models.py       User, Movie, Review, Comment
  auth.py         rejestracja, logowanie, profil
  movies.py       filmy, recenzje, komentarze, plakaty
  admin.py        panel admina (pod prefiksem /panel-<token>)
  main.py         /health dla load balancera
  security.py     log zdarzeń bezpieczeństwa, kontrola uprawnień, bramka panelu admina
  storage.py      walidacja i zapis plakatów
  templates/      szablony HTML
migrations/       migracje bazy (Alembic)
tests/            testy blokady logowania i panelu admina (pytest, SQLite w pamięci)
```

## Uruchomienie lokalne (DEV)

Wymagania: Python 3.11+, Docker Desktop.

1. Sklonuj repo i utwórz środowisko:

   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. Skopiuj `.env.example` do `.env` i ustaw `SECRET_KEY` (komenda do wygenerowania jest w pliku).

3. Uruchom bazę i utwórz tabele:

   ```bash
   docker compose up -d db
   flask db upgrade
   ```

4. Załóż konto admina (hasło poda się interaktywnie):

   ```bash
   flask create-admin admin admin@example.com
   ```

5. Start aplikacji:

   ```bash
   flask run
   ```

   Aplikacja: http://127.0.0.1:5000

Całość w kontenerach (aplikacja na gunicornie): `docker compose --profile app up --build`, adres http://127.0.0.1:8000.

Po zmianie modeli w `models.py`: `flask db migrate -m "opis zmiany"`, a potem `flask db upgrade`.

## Zabezpieczenia już w kodzie

| Zagrożenie | Zabezpieczenie |
|---|---|
| SQL injection | ORM SQLAlchemy, wszystkie zapytania parametryzowane |
| XSS | autoescape w Jinja, nowe linie zamieniane bezpiecznie (`nl2br`) |
| CSRF | token CSRF w każdym formularzu (Flask-WTF), akcje zmieniające dane tylko POST |
| Łamanie haseł | hashe scrypt (Werkzeug), limit 5 nieudanych logowań na minutę z IP, blokada konta na 15 min po 5 nieudanych próbach z rzędu |
| Enumeracja kont | ten sam komunikat i podobny czas odpowiedzi dla złego loginu i złego hasła |
| Przejęcie sesji | nowy token przy logowaniu, rejestr sesji w PostgreSQL, 30 min bezczynności i 8 h od logowania, unieważnianie przy wylogowaniu i blokadzie konta, ciasteczko HttpOnly i SameSite=Lax, Secure w Azure |
| Złośliwy upload | weryfikacja zawartości przez Pillow, ponowne kodowanie obrazka, losowa nazwa pliku, limit 2 MB |
| IDOR | sprawdzanie właściciela przy edycji i usuwaniu, panel admina tylko dla roli admin |
| Wykrycie panelu admina | panel pod losowym prefiksem `/panel-<token>`, link w menu wyłącznie dla administratora z ważną sesją panelu, dla pozostałych zwykłe 404 |
| Open redirect | parametr `next` po logowaniu tylko na ścieżki w aplikacji |
| Brak śladów ataku | log zdarzeń `SECURITY` (logowania, blokady, odmowy dostępu, odrzucone pliki) |

[L7 – zabezpieczenia aplikacji, schemat WAF i DDoS, procedura wdrożenia i pokaz w DevTools](docs/L7-zabezpieczenia.md)

## Blokada logowania (timeout)

Dwie warstwy, bo na uczelni wiele osób wychodzi z jednego IP:

1. **Limit z IP**: 5 nieudanych prób logowania na minutę (Flask-Limiter), potem błąd 429.
2. **Blokada konta**: po 5 nieudanych próbach z rzędu na to samo konto jest ono zablokowane na 15 minut. W tym czasie nawet poprawne hasło jest odrzucane, a komunikat jest ten sam co przy złym haśle, więc nie da się sprawdzić, które loginy istnieją. Poprawne logowanie zeruje licznik. Licznik i czas blokady są w tabeli `users` (kolumny `failed_logins`, `locked_until`), dlatego działają przy kilku instancjach aplikacji.

Ustawienia (zmienne środowiskowe): `LOGIN_MAX_ATTEMPTS` (domyślnie 5), `LOGIN_LOCK_MINUTES` (domyślnie 15). Skutek uboczny: osoba znająca nazwę konta może je zablokować na 15 minut. Za to nie da się go zgadywać hasłami.

## Panel admina pod ukrytym adresem

- Panel nie jest pod `/admin`, tylko pod `/panel-<token>/`. Token to 20 znaków wyliczonych z `SECRET_KEY` (stały między restartami i instancjami) albo własny z `ADMIN_PANEL_TOKEN` (12-64 litery i cyfry).
- Po zalogowaniu jako administrator w menu pojawia się przycisk „Panel admina”. Adres można też sprawdzić poleceniem `flask admin-url`.
- Dostęp ma tylko zalogowany użytkownik z rolą admin i **ważną sesją admina**. Każdy inny (gość, zwykły użytkownik, wygasła sesja) dostaje takie samo 404 jak dla nieistniejącej strony: bez przekierowania na logowanie, bez 403, bez 400 z CSRF. To dotyczy też podstron (`/panel-<token>/cokolwiek`) i niedozwolonych metod.
- Sesja admina wygasa po `ADMIN_SESSION_MINUTES` (domyślnie 15) bez aktywności w panelu. Po wygaśnięciu panel zwraca 404, a użytkownik jest wylogowany z całej aplikacji i musi zalogować się ponownie.
- W panelu jest przycisk "Wyloguj z panelu" (kończy sesję w całej aplikacji).
- Odmowy i wygaśnięcia trafiają do logu `SECURITY` (`admin_area_denied`, `admin_session_expired`).

## Testy

```bash
pip install pytest
python -m pytest tests -q
```

Testy używają SQLite w pamięci, nie potrzebują Dockera.

## Uwagi do wdrożenia w chmurze (L3, L4)

[Dokumentacja architektury L3 i wyniki testów](docs/L3-architektura-kinoteka.md)

[Proces CI/CD (L5): gałęzie, kontrole, wdrożenie, konfiguracja](docs/CI-CD.md)

- Azure Container Apps przekierowuje HTTP na HTTPS na ingressie i przekazuje ruch do Gunicorna na porcie `8000`. Przy `TRUSTED_PROXIES=1` oraz `SESSION_COOKIE_SECURE=true` aplikacja ustawia bezpieczne ciasteczka i wysyła HSTS w odpowiedziach HTTPS.
- Wszystkie repliki używają tego samego `SECRET_KEY`. Azure Files udostępnia plakatom wspólny katalog `UPLOAD_FOLDER`, a `RATELIMIT_STORAGE_URI` wskazuje na wewnętrzny Redis.
- `GET /live` sprawdza działanie procesu aplikacji. `GET /health` dodatkowo sprawdza bazę. Daty są zapisywane w UTC.
- Kontener uruchamia Gunicorna. Migracje w Azure wykonuje zadanie `kinoteka-migrate` przed publikacją rewizji. W lokalnym Docker Compose migracje uruchamia polecenie serwisu `web`.

Skrypt `infra/azure/deploy.ps1` uruchamia wdrożenie z aktywnej sesji Azure CLI w PowerShell 7. Gdy obraz jest zbudowany w Dockerze, przekaż jego tag jako `-LocalImage`. Skrypt obsługuje też archiwum przez `-ImageArchive` i `-Crane` oraz obraz już opublikowany w rejestrze przez `-PublishedTag`. Domyślny region to `francecentral`. Utworzenie zasobów wykorzystuje kredyt Azure.

## Zakres prac

| Lab | Temat |
|---|---|
| L1 | Wybór aplikacji do implementacji |
| L2 | Implementacja podstawowej funkcjonalności (środowisko DEV) |
| L3 | Projekt architektury w chmurze (load balancer, skalowalna baza, domena, TLS poza serwerem aplikacji) |
| L4 | Implementacja architektury w chmurze publicznej |
| L5 | Proces CI/CD |
| L6 | Bezpieczeństwo w CI/CD (SAST, DAST, sekrety) |
| L7 | Zabezpieczenia aplikacji, sesje, nagłówki oraz konfiguracja WAF i ochrony DDoS |
| L8 | Hardening infrastruktury (CIS, STIG, dobre praktyki, zalecenia producenta) |
| L9 | Testy bezpieczeństwa aplikacji i infrastruktury |
