# L8 — Hardening infrastruktury i kontenerów (Kinoteka)

## 1. Zakres i zastosowane standardy
Przegląd i utwardzenie konfiguracji objęły warstwę konteneryzacji (`Dockerfile`, `requirements.txt`), bazę PostgreSQL w Azure oraz szablon infrastruktury brzegowej (`infra/azure/edge.bicep`).

**Ważne:** na produkcji ruch przechodzi przez Cloudflare Free. Azure Front Door z `edge.bicep` jest tylko wariantem zapisanym w kodzie i nie jest wdrożony, więc zmiany w tym pliku nie działają na produkcji.

Zastosowane benchmarki i standardy:
* **CIS Docker Benchmark** — konfiguracja obrazu i uruchomienia kontenera.
* **Microsoft Cloud Security Benchmark (MCSB)** & **CIS Microsoft Azure Foundations** — konfiguracja PostgreSQL oraz wariantu z Azure Front Door, WAF i logowaniem diagnostycznym.
* **DISA STIG (wybrane wymagania)** — zasada najmniejszych uprawnień, szyfrowanie transmisji, przekazywanie logów bazy poza jej serwer.

## 2. Wyniki skanowania (PRZED vs PO)

| Narzędzie / Zakres | Stan PRZED | Stan PO | Główne znalezisko |
| :--- | :--- | :--- | :--- |
| **Trivy (`config`)** — `Dockerfile` | 1 błąd (`LOW`: `DS-0026`) | **0 błędów** (27/27) | Brak instrukcji `HEALTHCHECK` |
| **Trivy (`fs`)** — `requirements.txt` | 0 CVE (MED–CRIT), 0 sekretów | **0 CVE, 0 sekretów** | Brak podatnych zależności i wycieków |
| **Checkov (`dockerfile`)** | 64 zaliczone / **1 błąd** (`CKV_DOCKER_2`) | **65 zaliczonych / 0 błędów** | Brak instrukcji `HEALTHCHECK` |
| **Checkov (`bicep`)** — `edge.bicep` | 0 błędów krytycznych | **0 błędów** + hardening | Rozszerzenie WAF i logowania (MCSB/STIG) |

## 3. Poprawki hardeningowe

### 3.1. PostgreSQL (wdrożone na produkcji 15 grudnia 2026 r.)

| Ustawienie | Przed | Po | Standard |
| :--- | :--- | :--- | :--- |
| Eksport `PostgreSQLLogs` do Log Analytics `kinoteka-audit` | brak | włączony | MCSB LT-3, DISA Database SRG |
| `logfiles.retention_days` | 3 | 7 | CIS Azure Foundations 3.0.0, 5.2.4 |
| `connection_throttle.enable` | off | on | CIS Azure Foundations 3.0.0, 5.2.3 |
| Blokada usunięcia serwera (`CanNotDelete`) | brak | `kinoteka-pg-nodelete` | CIS Azure Foundations 3.0.0, 10.1 |

### 3.2. Obraz kontenera

1. **Dodanie `HEALTHCHECK` w `Dockerfile`**
   * **Zmiana:** Dodano sprawdzanie żywotności aplikacji na endpointcie `/live` z użyciem wbudowanego modułu Pythona (`urllib.request`), bez doinstalowywania zbędnych narzędzi typu `curl`/`wget` (minimalizacja powierzchni ataku).
   * **Standard:** CIS Docker Benchmark 4.6, Trivy `DS-0026`, Checkov `CKV_DOCKER_2`.

Azure Container Apps nie korzysta z `HEALTHCHECK`, tylko z własnych sond liveness i readiness na `/live`. Instrukcja działa przy uruchomieniu obrazu w Dockerze.

### 3.3. Wariant z Azure Front Door (tylko w kodzie, niewdrożony)

1. **Włączenie ochrony przed botami w Azure WAF (`infra/azure/edge.bicep`)**
   * **Zmiana:** Do polityki WAF (`kinotekaWaf`) obok `Microsoft_DefaultRuleSet` 2.1 dodano `Microsoft_BotManagerRuleSet` 1.0.
   * **Standard:** MCSB NS-6 (ochrona aplikacji webowych przed zautomatyzowanym ruchem i skanerami).

2. **Zwiększenie retencji logów do 90 dni (`infra/azure/edge.bicep`)**
   * **Zmiana:** Podniesiono `retentionInDays` w Log Analytics Workspace z `30` do `90` dni.
   * **Standard:** MCSB LT-6 (dłuższe okno na analizę powłamaniową). 90 dni to wybór zespołu, a nie wartość z STIG. Na produkcji `kinoteka-audit` ma 30 dni.

3. **Rozszerzenie logów diagnostycznych Front Door (`infra/azure/edge.bicep`)**
   * **Zmiana:** Obok `FrontDoorWebApplicationFirewallLog` włączono `FrontDoorAccessLog` oraz `FrontDoorHealthProbeLog`.
   * **Standard:** MCSB LT-3 (pełna widoczność ruchu przychodzącego i stanu backendu).

## 4. Elementy zweryfikowane ręcznie (już zgodne ze standardami)
* **Kontener bez uprawnień roota (CIS Docker 4.1 / STIG):** `Dockerfile` tworzy dedykowanego użytkownika `appuser` (UID `10001`), a obraz bazowy to minimalny `python:3.11-slim`.
* **Szyfrowanie na produkcji (MCSB DP-3):** Cloudflare odrzuca TLS 1.0 i 1.1, przekierowuje HTTP na HTTPS, a ingress Container Apps przyjmuje ruch tylko z adresów Cloudflare.
* **Wariant Front Door, szyfrowanie i izolacja ruchu (MCSB NS-2, DP-3):** wymuszone `minimumTlsVersion: 'TLS12'`, przekierowanie HTTP → HTTPS, `forwardingProtocol: 'HttpsOnly'`, wyłączona domyślna domena (`linkToDefaultDomain: 'Disabled'`) oraz komunikacja z Container Apps po **Private Link**.
* **Wariant Front Door, WAF w trybie aktywnej blokady:** `mode: 'Prevention'`, włączone `requestBodyCheck` oraz reguła rate-limitingu (`600 req/min`).
