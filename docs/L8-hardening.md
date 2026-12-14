# L8 — Hardening infrastruktury i kontenerów (Kinoteka)

## 1. Zakres i zastosowane standardy
Przegląd i utwardzenie konfiguracji objęły warstwę konteneryzacji (`Dockerfile`, `requirements.txt`) oraz infrastrukturę brzegową w Azure (`infra/azure/edge.bicep`).

Zastosowane benchmarki i standardy:
* **CIS Docker Benchmark** — konfiguracja obrazu i uruchomienia kontenera.
* **Microsoft Cloud Security Benchmark (MCSB)** & **CIS Microsoft Azure Foundations** — konfiguracja Azure Front Door, WAF oraz logowania diagnostycznego.
* **DISA STIG (wybrane wymagania)** — zasada najmniejszych uprawnień, szyfrowanie transmisji, retencja logów audytowych.

## 2. Wyniki skanowania (PRZED vs PO)

| Narzędzie / Zakres | Stan PRZED | Stan PO | Główne znalezisko |
| :--- | :--- | :--- | :--- |
| **Trivy (`config`)** — `Dockerfile` | 1 błąd (`LOW`: `DS-0026`) | **0 błędów** (27/27) | Brak instrukcji `HEALTHCHECK` |
| **Trivy (`fs`)** — `requirements.txt` | 0 CVE (MED–CRIT), 0 sekretów | **0 CVE, 0 sekretów** | Brak podatnych zależności i wycieków |
| **Checkov (`dockerfile`)** | 64 zaliczone / **1 błąd** (`CKV_DOCKER_2`) | **65 zaliczonych / 0 błędów** | Brak instrukcji `HEALTHCHECK` |
| **Checkov (`bicep`)** — `edge.bicep` | 0 błędów krytycznych | **0 błędów** + hardening | Rozszerzenie WAF i logowania (MCSB/STIG) |

## 3. Wdrożone poprawki hardeningowe

1. **Dodanie `HEALTHCHECK` w `Dockerfile`**
   * **Zmiana:** Dodano sprawdzanie żywotności aplikacji na endpointcie `/live` z użyciem wbudowanego modułu Pythona (`urllib.request`), bez doinstalowywania zbędnych narzędzi typu `curl`/`wget` (minimalizacja powierzchni ataku).
   * **Standard:** CIS Docker Benchmark 4.6, Trivy `DS-0026`, Checkov `CKV_DOCKER_2`.

2. **Włączenie ochrony przed botami w Azure WAF (`infra/azure/edge.bicep`)**
   * **Zmiana:** Do polityki WAF (`kinotekaWaf`) obok `Microsoft_DefaultRuleSet` 2.1 dodano `Microsoft_BotManagerRuleSet` 1.0.
   * **Standard:** MCSB NS-6 (ochrona aplikacji webowych przed zautomatyzowanym ruchem i skanerami).

3. **Zwiększenie retencji logów do 90 dni (`infra/azure/edge.bicep`)**
   * **Zmiana:** Podniesiono `retentionInDays` w Log Analytics Workspace z `30` do `90` dni.
   * **Standard:** MCSB LT-6 / STIG (zapewnienie okna czasowego do analizy powłamaniowej i audytu).

4. **Rozszerzenie logów diagnostycznych Front Door (`infra/azure/edge.bicep`)**
   * **Zmiana:** Obok `FrontDoorWebApplicationFirewallLog` włączono `FrontDoorAccessLog` oraz `FrontDoorHealthProbeLog`.
   * **Standard:** MCSB LT-3 (pełna widoczność ruchu przychodzącego i stanu backendu).

## 4. Elementy zweryfikowane ręcznie (już zgodne ze standardami)
* **Kontener bez uprawnień roota (CIS Docker 4.1 / STIG):** `Dockerfile` tworzy dedykowanego użytkownika `appuser` (UID `10001`), a obraz bazowy to minimalny `python:3.11-slim`.
* **Szyfrowanie i izolacja ruchu (MCSB NS-2, DP-3 / STIG):** wymuszone `minimumTlsVersion: 'TLS12'`, przekierowanie HTTP → HTTPS, `forwardingProtocol: 'HttpsOnly'`, wyłączona domyślna domena (`linkToDefaultDomain: 'Disabled'`) oraz komunikacja z Container Apps po **Private Link**.
* **WAF w trybie aktywnej blokady:** `mode: 'Prevention'`, włączone `requestBodyCheck` oraz reguła rate-limitingu (`600 req/min`).
