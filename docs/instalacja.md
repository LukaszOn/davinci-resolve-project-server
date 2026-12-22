# Sieć i instalacja

[Project Server](../README.pl.md) · [English](setup.md)

Przy działającym serwerze zachowaj dotychczasowy plik Compose. Zmiana wariantu może podłączyć pusty wolumin. Do instalacji z `docker-compose.yml` [dodaj panel jako osobną usługę](#dodanie-panelu-do-istniejącego-docker-composeyml).

## Opcje nowego serwera

Obrazy serwera i kopii dla Linux AMD64 oraz ARM64 są dostępne w GHCR. W pełnym repozytorium skopiuj `.env.example` do `.env`. Ustaw `POSTGRES_PASSWORD` i wybierz, gdzie mają trafić dane.

| Sposób instalacji | Gdzie są dane i kopie |
| --- | --- |
| [Domyślny](../README.pl.md#uruchom-nowy-serwer) | W katalogach `data/` i `backups/` obok `docker-compose.yml`. Zachowaj też katalog `deployment/`. |
| Z wbudowanym panelem WWW | W woluminach Dockera, chyba że podasz własne ścieżki. Wymaga katalogu `panel/` z repozytorium. |
| [Z jednego pliku](#instalacja-z-jednego-pliku) lub [z konfiguratora dla Windows](kreator.md) | Domyślnie w woluminach Dockera. Na NAS-ie możesz wskazać [własne katalogi](#najważniejsze-ustawienia). |

Jeśli chcesz zarządzać kontami w przeglądarce, ustaw w `.env` osobne hasło `PANEL_ADMIN_PASSWORD` (minimum 8 znaków) i dopisz poniższą linię.

```ini
COMPOSE_FILE=davinci-resolve-project-server-with-manager.yml
```

Po uruchomieniu serwera i utworzeniu biblioteki otwórz na serwerze [panel WWW](http://127.0.0.1:3012). Zaloguj się jako `admin`.

Jeśli potrzebujesz również **pgAdmin**, ustaw `COMPOSE_PROFILES=pgadmin`, `PGADMIN_DEFAULT_EMAIL` i oddzielne hasło `PGADMIN_DEFAULT_PASSWORD`. Tego adresu e-mail i hasła użyjesz do logowania w [pgAdmin](http://127.0.0.1:3001).

Użyj Docker Compose z obsługą [sekretów ze zmiennych środowiskowych](https://docs.docker.com/reference/compose-file/secrets/). Hasło zawierające `$` ujmij w [pojedyncze cudzysłowy](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/#env-file-syntax). Kontenery odczytują hasła z plików w `/run/secrets`. Usługa `panel-auth` działa bez sieci i zapisuje w prywatnym woluminie tylko skrót hasła do panelu.

Jeśli masz Pythona 3.10 lub nowszego, przed uruchomieniem wykonaj `python scripts/doctor.py`. Skrypt sprawdza m.in. nazwy bibliotek, adresy i katalogi. Nie uruchamia kontenerów ani nie wyświetla haseł. Przy stałej godzinie podaje termin następnej kopii. Dla stref innych niż UTC może być potrzebny pakiet `tzdata`.

Po [uruchomieniu serwera](../README.pl.md#uruchom-nowy-serwer) instalator panelu czeka na bibliotekę o nazwie z `RESOLVE_LIBRARY`.

## Resolve na drugim komputerze

1. Ustaw `POSTGRES_BIND_IP` w `.env` na adres LAN lub VPN serwera. Ogranicz ruch na porcie TCP 5432 do zaufanych urządzeń.
2. Po zamknięciu projektów wykonaj `docker compose up -d` z dotychczasową nazwą projektu i plikami Compose. Nowy adres obowiązuje też na lokalnym stanowisku.
3. W Managerze lub panelu WWW przyznaj dostęp indywidualnym kontom. [Sprawdź połączenie w Resolve](../README.pl.md#dołącz-do-biblioteki-zespołu) i zapis z konta montażysty.

Domyślna konfiguracja PostgreSQL nie szyfruje połączenia. Poza zaufaną siecią korzystaj z prywatnego VPN. Panele WWW mają oddzielne adresy. Do zdalnego dostępu ustaw `PANEL_BIND_IP` lub `PGADMIN_BIND_IP` na adres VPN serwera. Przy HTTPS przez serwer pośredniczący włącz `PANEL_SECURE_COOKIE=1`.

## Połączenie z desktopowym Managerem

Do włączenia kont w Managerze potrzebne są uprawnienia superużytkownika PostgreSQL. W sekcji **Połączenia → Zaawansowane** ustaw **Bazę połączenia** na `postgres`. Bibliotekę docelową wybierz na górnym pasku.

### Uprawnienia do biblioteki

Przed zmianą uprawnień poproś montażystę o zapisanie i zamknięcie projektów. Po odebraniu ostatniego dostępu serwer kończy sesje tej osoby w bibliotece. Blokada konta obejmuje cały serwer.

Jeśli po cofnięciu dostępu bezpośredniego konto nadal ma dostęp, sprawdź grupy w Managerze. Panel WWW też pokazuje uprawnienia nadane przez grupę. Gdy drugi administrator zmienił listę w trakcie edycji, odśwież ją i sprawdź ponownie wybraną osobę.

- **Hasło.** W panelu WWW wpisz nowe hasło lub zaznacz opcję wygenerowania. Zapisz je od razu.
- **Usunięcie konta.** Wpisz login, żeby potwierdzić. Jeśli konto jest właścicielem danych, PostgreSQL może zachować jego rolę z zablokowanym logowaniem. Wybierz inny login dla nowej osoby. Nie kasuj obiektów właściciela, żeby zwolnić nazwę.
- **Zdjęcie.** Wybierz JPG, PNG lub WebP, ustaw kadr i powiększenie, kliknij **Użyj zdjęcia** i zapisz konto. Po odświeżeniu Manager i panel WWW pokazują tę samą miniaturę do 128 KB. Resolve ma osobny profil.

Jeśli po aktualizacji nie widzisz biblioteki, [sprawdź serwer i wolumin](operacje.md#gdy-coś-nie-działa), zanim cokolwiek zapiszesz.

## Instalacja z jednego pliku

**Bez panelu WWW** możesz użyć [pliku podstawowego](../davinci-resolve-project-server.yml) z repozytorium.

**Z panelem WWW** pobierz plik `*-with-manager.yml` oraz `SHA256SUMS` z tego samego [wydania na GitHubie](https://github.com/LukaszOn/davinci-resolve-project-server/releases). Sprawdź sumę pliku. Ten wariant pobiera gotowy obraz panelu z GHCR. Instalator ma dostęp do danych PostgreSQL, więc używaj tylko zaufanego obrazu.

Jeśli brakuje tych plików, skorzystaj z [pełnego repozytorium](#opcje-nowego-serwera). Plik `*-with-manager.yml` w repozytorium buduje obraz z katalogu `panel/`. Samo skopiowanie tego pliku na NAS nie wystarczy.

1. W pustym katalogu zapisz wybrany plik jako `compose.yml`.
2. Obok utwórz prywatny `.env` z losowym `POSTGRES_PASSWORD`. Dla panelu ustaw też osobne `PANEL_ADMIN_PASSWORD`. Pomiń `COMPOSE_FILE`.
3. Uruchom `docker compose up -d`. Kiedy `docker compose ps postgres` pokaże `healthy`, [utwórz bibliotekę w Resolve](../README.pl.md#tworzenie-biblioteki). Na innym komputerze użyj [adresu serwera](#resolve-na-drugim-komputerze).

### Zmiana hasła administratora wbudowanego panelu

Zmień `PANEL_ADMIN_PASSWORD` w `.env`. Drugie polecenie wykonaj tylko po powodzeniu pierwszego.

```sh
docker compose run --rm --no-deps panel-auth
docker compose up -d --force-recreate --no-deps resolve-panel
```

Zaloguj się ponownie do panelu. Baza pozostaje uruchomiona.

## Dodanie panelu do istniejącego docker-compose.yml

Ta procedura zachowuje katalogi działającego serwera. Najpierw wykonaj [kopię serwera z kontami](operacje.md#cały-serwer-z-kontami). Instalator zmienia role i reguły `pg_hba.conf`.

W katalogu repozytorium użyj powłoki `sh` i Pythona 3. Zastąp `studio` nazwą istniejącej biblioteki. Pierwsze polecenie tworzy `panel/.env`. Jeżeli plik już istnieje, zachowaj go i pomiń ten krok.

```sh
python3 panel/configure.py init --db-host postgres --output panel/.env
PANEL_ENV_FILE=.env \
  PANEL_POSTGRES_CONTAINER="$(docker compose ps -q postgres)" \
  PANEL_POSTGRES_ADMIN="$(docker compose exec -T postgres printenv POSTGRES_USER)" \
  sh panel/install-db.sh studio
docker compose -f docker-compose.yml -f compose.panel.yml up -d --build
```

Instalator przechodzi do katalogu `panel/`, dlatego `PANEL_ENV_FILE=.env` wskazuje `panel/.env`. W tym pliku znajdziesz hasło do panelu i ustawienie ciasteczka HTTPS. Adres i port ustawiasz w głównym `.env`. Przy kolejnych uruchomieniach Compose zachowaj oba argumenty `-f`.

Aby dodać kolejną bibliotekę, powtórz tylko polecenie instalatora z trzema zmiennymi i nową nazwą biblioteki. Użyj tego samego pliku z hasłami.

## Unraid Community Apps

Jeśli w instalacji działa już panel WWW, otwórz go bez instalowania drugiego. Osobny kontener na Unraidzie służy do zarządzania kontami. Nie pokazuje stanu kopii.

W katalogu repozytorium zastąp `your-postgres` nazwą kontenera PostgreSQL i `studio` nazwą biblioteki. Przy pierwszej instalacji skrypt zapisze dane dostępowe w `panel/.env`. Zachowaj ten plik do kolejnych uruchomień.

```sh
PANEL_POSTGRES_CONTAINER=your-postgres PANEL_ENV_FILE="$PWD/panel/.env" \
  sh panel/install-db.sh studio
```

1. Wybierz **Apps → Project Manager for DaVinci Resolve**. Możesz też zapisać [szablon XML](../templates/davinci-project-manager.xml) z opublikowanego wydania w `/boot/config/plugins/dockerMan/templates-user/` i wybrać **Docker → Add Container**. Wersja robocza może wskazywać niedostępny jeszcze obraz.
2. Podaj adres PostgreSQL. Przepisz `PANEL_DB_USER` i `PANEL_DB_PASSWORD` z `panel/.env`. Ustaw osobne hasło administratora WWW.
3. Ogranicz dostęp do portu WebUI w sieci Unraid.

## Najważniejsze ustawienia

| Zmienna | Znaczenie |
| --- | --- |
| `POSTGRES_VERSION` | Domyślnie 18. Dostępne też 16 i 17. Zmiana głównej wersji wymaga [migracji](operacje.md#aktualizacja). |
| `RESOLVE_LIBRARY` | Nazwa biblioteki w Resolve. Domyślnie `studio`. Sam wpis w `.env` nie tworzy biblioteki. |
| `POSTGRES_DATA_DIR` | Katalog danych. W `docker-compose.yml` domyślnie `./data/postgres-<wersja>`. W nim PostgreSQL używa `<wersja>/docker`. |
| `BACKUP_DIR` | Osobny katalog kopii. Na NAS-ie podaj pełną ścieżkę na dysku obsługującym dowiązania twarde. |
| `PANEL_DB_USER` | Konto techniczne panelu, domyślnie `resolve_panel_agent`. Ustaw przed instalacją. |
| `PGADMIN_PORT`, `PANEL_PORT` | Porty WWW, domyślnie 3001 i 3012. |
