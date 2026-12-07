# L7. Zabezpieczenia Kinoteki

## Droga żądania po przełączeniu domen

```mermaid
flowchart LR
    U[Przeglądarka] -->|HTTPS do kinoteka.net.pl lub app.kinoteka.net.pl| F[Azure Front Door Premium]
    F --> W[WAF w trybie Prevention]
    W -->|HTTPS przez Private Link| I[Ingress Azure Container Apps]
    I -->|HTTP 8000| A[Repliki Flask i Gunicorn]
    A -->|TLS| P[(PostgreSQL: konta, filmy, sesje)]
    A --> R[(Redis: liczniki prób logowania)]
    A --> S[Azure Files: plakaty]
    W -. zdarzenia blokad .-> L[Log Analytics]
    A -. zdarzenia SECURITY .-> L
```

WAF jest funkcją Front Door. Na brzegu sieci Azure działa ochrona przed dużym ruchem sieciowym DDoS. WAF sprawdza żądania HTTP regułami Microsoft DRS 2.1, blokuje ścieżkę demonstracyjną oraz stosuje limit 600 żądań w minutę na źródłowy adres IP w danym punkcie brzegowym. Osoby korzystające z jednej sieci uczelnianej mogą dzielić limit. Wewnątrz środowiska ingress rozdziela zaakceptowane żądania między repliki aplikacji. Diagram przedstawia stan docelowy po wdrożeniu obu etapów i zmianie DNS.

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

## Jak uruchomić ochronę w Azure

Szablon [edge.bicep](../infra/azure/edge.bicep) uruchamia się oddzielnie od wydania aplikacji. Azure nalicza opłaty za profil Premium już od jego utworzenia. Dodatkowe opłaty mogą obejmować Private Link, ruch i zapis logów. Przed etapem 1 sprawdźcie dostępny kredyt i uprawnienia do edycji obu rekordów DNS. [Cennik Front Door](https://azure.microsoft.com/pricing/details/frontdoor/)

1. Wdróżcie aplikację zwykłym procesem CI/CD. Zapiszcie bieżące rekordy i TTL DNS. W istniejącej grupie zasobów utwórzcie profil, politykę, domeny i workspace.

   ```powershell
   az deployment group create -g rg-kinoteka -n kinoteka-edge-prepare --template-file infra/azure/edge.bicep
   ```

2. W **Front Door → Domains** odczytajcie tokeny weryfikacyjne dla obu domen. Dodajcie rekordy TXT pod nazwami podanymi w portalu (dla apex zwykle `_dnsauth`, dla subdomeny `_dnsauth.app`). Poczekajcie na zatwierdzenie domen. Zachowajcie dotychczasowe powiązania nazw w Container Apps, żeby ingress rozpoznawał oba hosty.
3. Zaplanujcie krótkie okno przełączenia. Wyłączenie publicznego dostępu dotyczy całego środowiska Container Apps i przerwie starą trasę. Włączcie wysyłkę logów, zamknijcie publiczne wejście, następnie wdróżcie prywatną trasę i powiązanie WAF.

   ```powershell
   az containerapp env update -g rg-kinoteka -n kinoteka-env-francecentral --logs-destination azure-monitor --public-network-access Disabled
   az deployment group create -g rg-kinoteka -n kinoteka-edge-connect --template-file infra/azure/edge.bicep --parameters connectOrigin=true
   ```

4. W **Container Apps Environment → Networking → Private endpoint connections** zatwierdźcie żądanie od utworzonego profilu z opisem `Kinoteka L7 Front Door`. W Front Door sprawdźcie stan wdrożenia trasy, WAF i certyfikatów. Adres endpointu jest w wyniku wdrożenia pod `endpointHost`. W DNS skierujcie `app` rekordem CNAME na ten adres. Dla domeny głównej użyjcie aliasu Azure DNS lub funkcji ALIAS/ANAME/CNAME flattening u operatora DNS. Dla domeny głównej sprawdzajcie również komunikaty o ponownej walidacji certyfikatu.
5. Sprawdźcie `/live`, `/health`, logowanie, formularz i wylogowanie przez każdą z domen. Spróbujcie otworzyć standardowy adres Container Apps z internetu. Powinien odmówić dostępu do aplikacji. Sondy wewnętrzne powinny pozostać zdrowe. Sprawdźcie zdarzenie logowania z klienta o znanym IP. Gdy potwierdzicie dwa zaufane skoki w `X-Forwarded-For` (Front Door i ingress) oraz zamknięcie bezpośredniego wejścia, ustawcie `TRUSTED_FOR_PROXIES=2` przez `az containerapp update -g rg-kinoteka -n kinoteka --set-env-vars TRUSTED_FOR_PROXIES=2`. Ponownie porównajcie IP klienta z polem `ip` w logu i sprawdźcie logowanie po HTTPS. Wartość dla protokołu pozostaje `TRUSTED_PROXIES=1`.
6. W razie wycofania najpierw przywróćcie `TRUSTED_FOR_PROXIES=1`, następnie publiczny dostęp środowiska i poprzednie rekordy DNS. Potwierdźcie logowanie przez starą trasę. Po propagacji DNS można usunąć osobno zasoby Front Door, WAF i zbędne powiązania diagnostyczne. Workspace zawiera historię. Grupa `rg-kinoteka` zawiera również produkcyjną aplikację, bazę i plakaty.

## Co pokazać prowadzącemu

1. Otwórz **DevTools → Network**, odśwież stronę po HTTPS i wybierz dokument HTML. W **Response Headers** pokaż `Content-Security-Policy` z `script-src 'none'` (Kinoteka działa bez JavaScriptu), `frame-ancestors 'none'` i `X-Frame-Options: DENY` (zakaz osadzania w ramce), `X-Content-Type-Options: nosniff`, HSTS i `Cache-Control: no-store` (strony dynamiczne).
2. W **Application → Cookies** pokaż flagi ciasteczka `session`. `Secure` ogranicza wysyłkę do HTTPS, `HttpOnly` blokuje odczyt przez JavaScript, a `SameSite=Lax` ogranicza wysyłkę przy żądaniach z innych witryn. Na projektorze zakryj wartość ciasteczka.
3. Zaloguj się zwykłym kontem, spróbuj wejść do panelu, następnie zaloguj się administratorem i pokaż ten sam adres. Do demonstracji timeoutu lokalnie można przed startem ustawić `SESSION_MINUTES=1`. Zaloguj się, odczekaj ponad minutę i otwórz formularz dodawania filmu.
4. W Azure otwórz profil **kinoteka-edge**, pokaż domeny, trasę i prywatny origin. W **kinotekaWaf** pokaż **Prevention**, zestaw reguł zarządzanych i limit żądań. Otwórz raz `/l7-waf-demo`. Po przełączeniu domeny zobaczysz 403. W workspace sprawdź wpis z nazwą reguły `LabDemo`. Ta demonstracja potwierdza blokadę WAF. Ochronę sieciową DDoS omawiamy na podstawie właściwości usługi. [Ochrona DDoS Front Door](https://learn.microsoft.com/azure/frontdoor/front-door-ddos)
5. W **Log Analytics → Logs** zestaw logowanie i wylogowanie po polu `ref`. Po pierwszych zdarzeniach poczekaj na zapis w obu tabelach.

   ```kusto
   ContainerAppConsoleLogs
   | where ContainerAppName == "kinoteka" and Log has "SECURITY"
   | project TimeGenerated, Log
   | order by TimeGenerated desc
   ```

   ```kusto
   AzureDiagnostics
   | where Category == "FrontDoorWebApplicationFirewallLog" and ruleName_s has "LabDemo"
   | project TimeGenerated, ruleName_s, action_s
   | order by TimeGenerated desc
   ```
