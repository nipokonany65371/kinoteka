# L7. Zabezpieczenia Kinoteki

## Wybrany wariant i stan wdrożenia

Na laboratorium używamy **Cloudflare Free** przed aplikacją w **Azure Container Apps**. Cloudflare obsługuje publiczny DNS, certyfikat na brzegu, WAF, ograniczanie liczby żądań i ochronę DDoS. Ingress Container Apps rozdziela ruch między repliki. Certyfikaty są obsługiwane przez usługi proxy, poza procesem Flask/Gunicorn.

Stan sprawdzony 8 grudnia 2026 r.

| Element | Stan |
|---|---|
| Cloudflare | Domena `kinoteka.net.pl` aktywna w planie Free. Część resolverów może jeszcze pamiętać poprzednią delegację. |
| DNS | Serwery `finley.ns.cloudflare.com` i `gloria.ns.cloudflare.com`. Rekord A domeny głównej wskazuje na ingress Azure, CNAME `app` na nazwę aplikacji Container Apps. Oba rekordy mają włączone proxy. Zachowane TXT `asuid` i `asuid.app`. |
| WAF i DDoS | Reguła demonstracyjna i limit żądań aktywne. Ochrona zarządzana Free oraz DDoS włączona w usłudze. Obie domeny przez Cloudflare zwróciły 200 dla strony głównej i 403 dla `/l7-waf-demo`. Sondy `/live` i `/health` domeny głównej zwróciły 200. |
| TLS | Zapisane `Full (strict)`, `Always Use HTTPS` oraz minimum TLS 1.2. Universal SSL aktywny, ważny do 8 marca 2027 r., zarządzany przez Cloudflare. Ingress Azure korzysta z certyfikatu Origin CA dla obu domen, ważnego do 8 grudnia 2027 r. |
| Aplikacja | Kod L7 jest na `dev`. Azure nadal uruchamia obraz `df6675c30f6d` z `main`, sprzed zmian L7. Nagłówki i nowe sesje z tabeli poniżej wymagają wydania tej wersji aplikacji. |
| Obejście WAF | Ingress dopuszcza 15 zakresów IPv4 Cloudflare i odrzuca pozostałe adresy. Bezpośredni adres Container Apps zwrócił 403, a obie domeny przez Cloudflare nadal 200. Powiązanie ruchu z konkretną strefą wymaga dodatkowego mechanizmu, ponieważ zakresy Cloudflare są wspólne. |
| IP w audycie aplikacji | W Azure przygotowano `TRUSTED_FOR_PROXIES=2` przy `TRUSTED_PROXIES=1`. Obecny obraz z `main` nie obsługuje osobnej zmiennej dla IP i nadal zapisuje IP Cloudflare. Weryfikacja rzeczywistego IP klienta pozostaje do powtórzenia po wydaniu L7. |
| Audyt | Kod zapisuje zdarzenia `SECURITY` do strumienia aplikacji. Trwałe zbieranie logów środowiska nie jest skonfigurowane. |

Szablon [edge.bicep](../infra/azure/edge.bicep) pozostaje alternatywą z Azure Front Door Premium, Private Link i Log Analytics. Nie został wdrożony w wybranym wariancie. Uruchomienie go tworzy dodatkowo płatne zasoby.

## Droga żądania przez Cloudflare

```mermaid
flowchart LR
    U[Przeglądarka] -->|HTTPS do kinoteka.net.pl lub app.kinoteka.net.pl| C[Cloudflare Free / TLS / DDoS]
    C --> W[WAF / reguły zarządzane Free / limit żądań]
    W -->|HTTPS / Full strict| I[Publiczny ingress Azure Container Apps / tylko IP Cloudflare]
    I -->|HTTP 8000| A[Repliki Flask i Gunicorn]
    A -->|TLS| P[(PostgreSQL: konta, filmy, sesje)]
    A --> R[(Redis: liczniki prób logowania)]
    A --> S[Azure Files: plakaty]
    W -. zdarzenia blokad .-> E[Cloudflare Security Events]
    A -. zdarzenia SECURITY .-> L[Strumień konsoli aplikacji]
    D[Klient bezpośrednio do originu] -. blokada IP / 403 .-> I
```

Cloudflare kończy połączenie TLS klienta, sprawdza żądanie i zestawia osobne połączenie HTTPS do ingressu Azure z weryfikacją certyfikatu. Ingress przekazuje ruch do kontenera na port 8000. Wspólne PostgreSQL, Redis i Azure Files pozwalają replikom korzystać z tych samych kont, sesji, liczników i plakatów.

Plan Free zawiera Cloudflare Free Managed Ruleset, własne reguły i jedną regułę ograniczania liczby żądań. Zakres reguł zarządzanych jest mniejszy niż w płatnych planach. Security Events korzysta z próbkowanych danych, dlatego brak pojedynczego wpisu nie dowodzi braku blokady. [Zakres WAF](https://developers.cloudflare.com/waf/)

Automatyczna ochrona DDoS obejmuje ruch kierowany przez Cloudflare. Jej działanie omawiamy na podstawie konfiguracji usługi, bez generowania ataku. Ingress Azure odrzuca połączenia spoza zakresów Cloudflare. Te reguły ograniczają dostęp HTTP do aplikacji, a ruch omijający brzeg Cloudflare nie korzysta z jego ochrony DDoS. [Ochrona DDoS](https://developers.cloudflare.com/ddos-protection/)

## Reguły zapisane w Cloudflare

W **Security → Security rules** są aktywne następujące reguły dla hostów `kinoteka.net.pl` oraz `app.kinoteka.net.pl`.

| Nazwa | Warunek i działanie |
|---|---|
| `L7 - blokada demonstracyjna` | Dokładna ścieżka `/l7-waf-demo`, akcja **Block**. Pozostałe ścieżki nie pasują do tej reguły. |
| `L7 - limit 100 zadan na 10 sekund` | Limit 100 żądań w 10 sekund na IP, akcja **Block** na 10 sekund. Osoby korzystające ze wspólnego publicznego IP dzielą limit. |

Wyrażenie reguły demonstracyjnej

```text
(http.host in {"kinoteka.net.pl" "app.kinoteka.net.pl"} and http.request.uri.path eq "/l7-waf-demo")
```

Wyrażenie reguły ograniczającej ruch

```text
(http.host in {"kinoteka.net.pl" "app.kinoteka.net.pl"})
```

W **Security → Settings** zestaw reguł zarządzanych Free jest zawsze aktywny. W widoku ochrony DDoS potwierdzono aktywną ochronę HTTP, TLS i warstwy sieciowej. Reguła demonstracyjna służy do bezpiecznego pokazania blokady na brzegu, a limit żądań jest dodatkowym mechanizmem obok automatycznej ochrony DDoS.

## Co sprawdza aplikacja

| Mechanizm | Zachowanie w Kinotece |
|---|---|
| Tożsamość | Przy logowaniu aplikacja porównuje hasło z jego skrótem. Flask-Login wczytuje konto z bazy. Serwer sprawdza też, czy konto jest aktywne i czy rola zgadza się z rolą zapisaną przy logowaniu. |
| Uprawnienia | Użytkownik może edytować własną recenzję. Administrator z ważną sesją panelu może usunąć cudzy wpis. Zwykły użytkownik, który zna adres panelu, dostaje 404. |
| Dane wejściowe | Serwer sprawdza m.in. ocenę 1–10, rok filmu i długość recenzji. Przy plakacie sprawdza rzeczywisty format obrazu, koduje go ponownie i ogranicza rozmiar przesyłanego żądania do 2 MB. Formularze POST wymagają tokenu CSRF. |
| Sesja | Po każdym poprawnym logowaniu powstaje nowy losowy token. Przeglądarka dostaje podpisane ciasteczko, PostgreSQL przechowuje skrót tokenu. Każda replika korzysta z tego samego rejestru. Wylogowanie usuwa wpis, a blokada konta unieważnia wszystkie jego sesje. |
| Czas | Domyślnie po 30 minutach bez aktywności lub 8 godzinach od logowania serwer wymaga ponownego zalogowania. Plakaty, CSS i sondy zdrowia nie przedłużają dostępu. Panel ma dodatkowy limit 15 minut bez aktywności w panelu. Timeout jest egzekwowany przy następnym żądaniu. |
| Audyt | W strumieniu aplikacji wpisy `SECURITY` informują m.in. o logowaniu, odmowie dostępu, wylogowaniu i odrzuceniu starej sesji. Pole `ref` łączy zdarzenia jednego logowania. To osobna losowa wartość bez uprawnień. Gdy przeglądarka sama usunie wygasłe ciasteczko, następne żądanie przychodzi już jako anonimowe. |

Przy pierwszym wdrożeniu nowej wersji dotychczas zalogowane osoby muszą zalogować się ponownie. Standardowy workflow przed zmianą obrazu wykonuje migrację tabeli `login_sessions` i nadaje uprawnienia roli aplikacji.

## Nagłówki i ciasteczko sesji w kodzie L7

| Nagłówek | Wartość lub warunek |
|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'none'; style-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` |
| `X-Frame-Options` | `DENY` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Cache-Control` | `no-store` dla odpowiedzi dynamicznych i błędów. Poprawne odpowiedzi CSS i plakatów mogą być buforowane. |
| `Strict-Transport-Security` | `max-age=31536000`, gdy włączone `SESSION_COOKIE_SECURE` i aplikacja rozpoznaje żądanie jako HTTPS. |

Ciasteczko `session` ma `HttpOnly`, `SameSite=Lax` i, przy produkcyjnej konfiguracji `SESSION_COOKIE_SECURE=true`, `Secure`. Serwer egzekwuje czas ważności w rejestrze sesji. Zmiana flag ciasteczka nie zastępuje unieważnienia tokenu po stronie serwera.
