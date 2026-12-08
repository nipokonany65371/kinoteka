# L5 · Proces CI/CD Kinoteki

Pipeline jest zapisany w `.github/workflows/ci-cd.yml`. Zasady ochrony gałęzi są w `.github/rulesets/`. Schemat procesu: kod i kontrole automatyczne, przegląd i scalenie, wdrożenie do Azure.

![Schemat procesu CI/CD](schemat-ci-cd.png)

Schemat do edycji: [schemat-ci-cd.drawio](schemat-ci-cd.drawio) (otwórz w diagrams.net). Wersja wektorowa: [schemat-ci-cd.svg](schemat-ci-cd.svg).

## Gałęzie

| Gałąź | Rola | Ochrona |
|---|---|---|
| `feature/...` (krótkie, z `dev`) | Praca nad jedną zmianą | Brak, wystarczy PR |
| `dev` | Integracja zmian. Tu trafia gotowa praca, tu CI działa przy każdym PR i pushu | PR, 1 akceptacja, bramka `ci-gate`, scalanie squash |
| `main` | Wersja, która jest (albo za chwilę będzie) na produkcji | PR, 1 akceptacja od innej osoby, bramka `ci-gate`, branch aktualny, rozwiązane uwagi, scalanie merge commit, także dla administratorów |

Codzienna praca:

1. `git switch dev && git pull`, potem `git switch -c feature/nazwa`.
2. Commity i push gałęzi, PR `feature/nazwa` do `dev`. CI rusza sam.
3. Po akceptacji i zielonym CI scalenie (squash) do `dev`.
4. Gdy `dev` jest gotowy do wydania: PR `dev` do `main`. Jedna akceptacja, zielone CI, scalenie.
5. Po scaleniu CI rusza jeszcze raz na `main`, a potem czeka ręczna akceptacja wdrożenia.

Hotfix: gałąź z `main`, PR do `main`, a potem PR `main` do `dev`, żeby poprawka nie zginęła.

## Etapy CI

Każdy kolejny etap rusza dopiero po sukcesie poprzedniego.

1. **Analiza statyczna.** Gitleaks (wycieki sekretów w kodzie i całej historii gita, obraz przypięty do wersji), Ruff (błędy i nieużywany kod, konfiguracja w `ruff.toml`), Bandit (SAST dla `app`, `infra`, `scripts`, od poziomu średniego), pip-audit (znane podatności zależności z `requirements.txt`).
2. **Testy dynamiczne.** Pytest (`tests/`, SQLite w pamięci, raport JUnit jako artefakt).
3. **Weryfikacja obrazu.** Na PostgreSQL 17 i Redis 7.4 (te same wersje główne co w Azure):
   - budowa obrazu z `Dockerfile`,
   - migracja i nadanie uprawnień dokładnie tym poleceniem, które wykonuje zadanie `kinoteka-migrate`,
   - start aplikacji rolą `kinoteka_app` (jak w produkcji), więc nowa tabela bez wpisu w `grant_runtime.py` wywali ten etap,
   - smoke test `scripts/smoke_test.py`: `/live`, `/health`, strona główna, rejestracja, logowanie, wylogowanie,
   - OWASP ZAP Baseline (skan pasywny). Ostrzeżenia trafiają do raportu `raport-zap` i na razie nie blokują scalenia.
4. **Bramka `ci-gate`.** Sprawdza, że wszystkie trzy etapy mają wynik `success`. Pominięcie, błąd, timeout i anulowanie to porażka. To jedyna kontrola wymagana przez reguły gałęzi.

Nowy commit w PR uruchamia kontrole od nowa i unieważnia wcześniejsze akceptacje (`dismiss_stale_reviews_on_push`, `require_last_push_approval`).

## Wdrożenie (CD)

Rusza tylko po pushu na `main` (czyli po scaleniu) i tylko gdy `ci-gate` jest zielony.

1. Job czeka na akceptację środowiska `production`. Dopóki nikt nie zatwierdzi, nic się nie dzieje. Odrzucenie kończy job bez zmian w Azure.
2. Obraz przetestowany w etapie weryfikacji (ten sam, nie budowany drugi raz) trafia do Azure Container Registry z tagiem `kinoteka:<12 znaków commita>`.
3. Zapamiętanie obecnego obrazu aplikacji (do wycofania).
4. Zadanie `kinoteka-migrate` dostaje nowy obraz i jest uruchamiane. Porażka tutaj zatrzymuje wdrożenie, aplikacja zostaje na starej wersji.
5. `az containerapp update` tworzy nową rewizję aplikacji. Azure przełącza ruch dopiero, gdy rewizja przejdzie sondy gotowości (`/live`).
6. Smoke test na `https://kinoteka.net.pl`: `/live`, `/health`, logowanie kontem testowym, odczyt filmu, wylogowanie.
7. Jeśli krok 5 lub 6 zawiedzie, aplikacja wraca do zapamiętanego obrazu.

Wycofanie zmienia tylko obraz aplikacji. Migracja z kroku 4 zostaje w bazie, dlatego **każda migracja musi być zgodna wstecz**: poprzednia wersja aplikacji ma działać na nowym schemacie. W praktyce: najpierw dodajemy kolumny i tabele (nowa wersja je używa), a usuwamy lub zmieniamy stare dopiero w następnym wydaniu, gdy nic ich już nie czyta.

Aplikacje można zatrzymywać dla oszczędności (Redis `kinoteka-limits` i `kinoteka`). Wdrożenie samo je włącza, ale bez Redisa logowanie i rejestracja kończą się błędem 500, bo limiter nie ma gdzie liczyć prób, a `/live` i `/health` tego nie widzą. Ręczny start: `az rest --method post --url https://management.azure.com/subscriptions/<id>/resourceGroups/rg-kinoteka/providers/Microsoft.App/containerApps/<nazwa>/start?api-version=2025-01-01`.

Wdrożenie ręczne (gdy akceptacja została odrzucona albo pipeline jest niedostępny): `infra/azure/deploy.ps1 -PublishedTag kinoteka:<tag>` z obrazem już wgranym do rejestru.

## Jednorazowa konfiguracja

Pipeline jest gotowy, ale potrzebuje trzech rzeczy po stronie GitHuba i Azure.

### 1. Gałąź `dev`

```powershell
git switch main; git pull; git push origin main:refs/heads/dev
```

### 2. Reguły gałęzi

```powershell
gh api -X POST repos/nipokonany65371/kinoteka/rulesets --input .github/rulesets/main.json
gh api -X POST repos/nipokonany65371/kinoteka/rulesets --input .github/rulesets/dev.json
```

Reguły nie mają wyjątków (`bypass_actors` puste), więc obowiązują też administratora repozytorium. Wymagana kontrola `ci-gate` musi istnieć, zanim pierwszy PR da się scalić, dlatego najpierw scal workflow, a reguły włącz zaraz po tym (albo tuż przed pierwszym PR po scaleniu).

### 3. Azure: tożsamość dla GitHuba (OIDC, bez haseł)

GitHub loguje się do Azure krótkotrwałym tokenem, w repozytorium nie ma żadnego klucza. Tożsamość jest przypisana do środowiska `production`, więc działa tylko po akceptacji.

```powershell
$sub = az account show --query id -o tsv
$tenant = az account show --query tenantId -o tsv
$app = az ad app create --display-name kinoteka-github-deploy --query appId -o tsv
az ad sp create --id $app
@'
{"name":"github-production","issuer":"https://token.actions.githubusercontent.com","subject":"repo:nipokonany65371/kinoteka:environment:production","audiences":["api://AzureADTokenExchange"]}
'@ | Set-Content -Encoding utf8 $env:TEMP\fed.json
az ad app federated-credential create --id $app --parameters "@$env:TEMP\fed.json"
az role assignment create --assignee $app --role Contributor --scope "/subscriptions/$sub/resourceGroups/rg-kinoteka"
az role assignment create --assignee $app --role AcrPush --scope (az acr list -g rg-kinoteka --query "[0].id" -o tsv)
```

Subskrypcja Azure for Students bywa ograniczona w Entra ID. Jeśli `az ad app create` odmówi, trzeba ustalić alternatywę.

### 4. Środowisko `production` w GitHubie

Settings, Environments, New environment `production`:

- Required reviewers: osoba, która zatwierdza wdrożenia.
- Deployment branches: tylko `main`.
- Secrets: `AZURE_CLIENT_ID` (to `$app`), `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `SMOKE_USERNAME`, `SMOKE_PASSWORD`.
- Variables: `AZURE_RESOURCE_GROUP` (`rg-kinoteka`), `ACR_NAME` (nazwa rejestru, widoczna w `az acr list -g rg-kinoteka --query "[].name"`).

Konto `SMOKE_USERNAME` to zwykłe konto użytkownika (nie admin), założone raz przez rejestrację na produkcji.

## Co pipeline sprawdza, a czego nie

- Testy pytest używają SQLite w pamięci, nie Postgresa i Redisa. Pełną ścieżkę na Postgresie i Redisie pokrywa etap weryfikacji (migracje, uprawnienia, smoke test).
- ZAP Baseline jest skanem pasywnym. Ostrzeżenia są dostępne w raporcie. Testy pytest sprawdzają wymagane nagłówki aplikacji i atrybuty ciasteczka dla HTTPS.
- Akcje GitHub są przypięte do wersji głównych (`@v7`), nie do skrótów commitów. Przypięcie do SHA to temat L6.
