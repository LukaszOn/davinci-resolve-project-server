# Konfigurator serwera

[Project Server](../README.pl.md) · [English](wizard.md)

W Managerze 0.10.0 RC2 dla Windows x64 przygotujesz pliki do uruchomienia serwera w Dockerze. Możesz to zrobić bez połączenia z bazą. Jeśli serwer już działa, [wczytaj obecną konfigurację](#zmiana-konfiguracji-z-managera), żeby zachować hasła i podłączyć właściwe dane.

## 1. Przygotuj pliki

Otwórz **Konfigurator**. Do pierwszej instalacji przygotuj pusty katalog danych lub nowy wolumin.

1. **Serwer**. Wybierz **Jeden serwer**, podaj nazwę biblioteki i wersję PostgreSQL. Jeśli Resolve działa na tym samym komputerze, zostaw adres `127.0.0.1`. Puste pole **Hasło postgres** pozwala wygenerować losowe hasło.
2. **Kopie i usługi**. Wybierz godzinę i strefę czasową (domyślnie UTC). Żeby sprawdzać każdą kopię, włącz **Testuj odtwarzanie kopii**. [Sprawdź, ile pamięci potrzebujesz](operacje.md#automatyczne-sprawdzanie-kopii).
3. **Podsumowanie**. Sprawdź adres, nazwę biblioteki i miejsce zapisu kopii. Kliknij **Przygotuj pliki**.
4. **Pliki**. Kliknij **Zapisz ZIP** dla każdego serwera. **Archiwum zawiera hasła.** Zachowaj je w prywatnym katalogu. Hasło skopiowane do schowka może trafić do historii lub synchronizacji.

Nazwę projektu Compose, port i katalogi zmienisz w kroku **Serwer → Zaawansowane**. Puste pola ścieżek oznaczają woluminy Dockera. Na NAS-ie wskaż oddzielne katalogi na dane i kopie.

### Kiedy wybrać dwa serwery

Jeśli chcesz utrzymywać replikę biblioteki na drugim komputerze, w pierwszym kroku wybierz **Dwa serwery**. Przygotuj dwa hosty o tej samej architekturze, stałe adresy IPv4 i login montażysty do pracy awaryjnej. Replika używa własnego woluminu.

Połącz serwery w zaufanej sieci LAN lub przez szyfrowany VPN. PostgreSQL musi widzieć adres repliki. Jeżeli widzi adres bramy, sprawdź reguły NAT.

### Praca bez internetu

Jeżeli serwery łączą się przez VPN, możesz podać dodatkowy adres LAN głównego serwera dla Resolve i Managera. Oba adresy muszą należeć do hosta. Gdy para działa wyłącznie w zaufanej sieci LAN, dodatkowy adres zostaw pusty. Ogranicz dostęp do zaufanych urządzeń.

Przy utracie internetu pracuj lokalnie, jeśli główny serwer jest dostępny. Gdy wróci sieć, sprawdź replikację. Po utracie slotu wymagana jest odbudowa repliki. Poniższa procedura z `lan-only.yml` dotyczy tylko pary z dodatkowym adresem LAN.

<details><summary>Restart bez adresu VPN</summary>

Tylko gdy główny pozostaje jedynym serwerem do zapisu, a Docker nie może przypisać adresu VPN. W tym samym katalogu, z tym samym projektem, woluminem i gotowymi obrazami, użyj `docker compose -f lan-only.yml up -d --no-build`. Po powrocie VPN zamknij projekty i wróć do `docker compose -f compose.yml up -d --no-build`. Zmiana portów odtwarza kontener. Nie uruchamiaj obu wariantów równolegle.

</details>

## 2. Uruchom serwer w Dockerze

Zacznij od serwera głównego. Prześlij przez SSH tylko jego ZIP. Rozpakuj go w prywatnym katalogu i otwórz `START.txt`. W katalogu z `.env` i `compose.yml` wykonaj kolejno poniższe polecenia. Potrzebujesz aktualnego Docker Compose z BuildKit.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps -a
```

Jeżeli korzystasz z edytora Compose na NAS-ie, możesz w nim utworzyć nowy projekt. Wklej `compose.yml`, a zawartość `.env` dodaj do zmiennych środowiskowych. Włącz budowanie obrazów. Gdy edytor nie obsługuje `dockerfile_inline` lub `secrets.environment`, użyj terminala i plików z ZIP-a.

Gdy przy `postgres` zobaczysz `healthy`, [utwórz bibliotekę w Resolve](../README.pl.md#tworzenie-biblioteki). Użyj nazwy z `RESOLVE_LIBRARY` i konta `postgres` z hasłem `POSTGRES_PASSWORD`. [Wykonaj pierwszą kopię](operacje.md#kopia-biblioteki) i sprawdź odtwarzanie. [Panel WWW i pgAdmin](instalacja.md#opcje-nowego-serwera) są domyślnie dostępne na serwerze.

### Jak podłączyć Managera

1. W **Połączeniach** podaj adres, port i bazę połączenia `postgres`. Domyślna instalacja nie ma certyfikatu TLS. Lokalnie lub przez prywatny VPN wybierz **Preferuj TLS** i sprawdź, czy połączenie jest szyfrowane.
2. Wybierz bibliotekę i odśwież dane. W **Kopiach zapasowych** sprawdź datę ostatniej kopii serwerowej i upewnij się, że plik jest na dysku.
3. Aby dodać montażystę, jako administrator PostgreSQL wybierz **Użytkownicy → Włącz konta**. Jeśli Manager wyświetli brakujące reguły, dopisz je do `pg_hba.conf`, przeładuj konfigurację i kliknij **Sprawdź reguły**. Kiedy kontrola się powiedzie, potwierdź instalację. Manager sam nie zmienia plików na serwerze.

### Jeśli masz drugi serwer

Utwórz zwykłe konto montażysty z loginem podanym w konfiguratorze, hasłem SCRAM i prawem zapisu do biblioteki. Sprawdź zapis w Resolve na serwerze głównym.

Na drugim serwerze rozpakuj jego własny ZIP i wykonaj instrukcje z `START.txt`. Przy pierwszym uruchomieniu replika pobiera dane na pusty wolumin i sprawdza kopię. Nie udostępnia portu. Zachowaj oba pakiety, nazwy projektów i woluminy. Ponowne utworzenie pary od zera zmienia hasła i identyfikatory.

## 3. Sprawdź replikację

Wybierz **Replikacja → Sprawdź**. Kreska oznacza brak pomiaru. Szacowany czas zależy od tempa zapisów i rezerwy WAL. Historia obejmuje zmiany zaobserwowane na tym komputerze.

Na głównym oczekuj `streaming_clients=1` i `reply_recent=true`.

```sh
docker compose exec -T -u postgres postgres sh /opt/replication/status.sh
```

Na zapasowym oczekuj `standby_streaming`.

```sh
docker compose exec -T -u postgres standby sh /opt/replication/status.sh
```

Po zapisie testowym sprawdź, czy `sender_gap_bytes` na głównym wraca do zera. Długa przerwa może wyczerpać limit WAL i wymagać odbudowy repliki. Webhook kreatora dotyczy kopii. [Monitoring replikacji](replikacja.md#dłuższe-przerwy-i-powiadomienia) wymaga osobnego ustawienia.

## Awaria i ręczne przełączenie

**Sama utrata łączności nie potwierdza awarii.** Zamknij projekty na wszystkich stanowiskach. Przy planowanej próbie zatrzymaj zapisy, sprawdź synchronizację i wykonaj kopię. Odizoluj dawny serwer główny od klientów i zablokuj ponowny start. Jeśli nie możesz potwierdzić izolacji, przerwij.

### Z Managerem

Tylko dla oryginalnej pary z kreatora, z zachowaną nazwą projektu Compose i woluminem. Przygotuj dostęp do lokalnego Dockera na replice, Bash i działające konto montażysty. Skrypt wymaga plików `compose.yml`, `writer.yml` i `.env` z zaufanego katalogu repliki. Starszą parę zaktualizuj przed awarią. Wczytaj oba ZIP-y, zapisz nowe pliki i przebuduj obrazy pod oryginalnymi nazwami. Sam skrypt nie aktualizuje obrazu.

1. Wybierz **Replikacja → Przełączenie awaryjne** i rozłącz Managera. Rozłączenie aplikacji nie izoluje serwera.
2. W katalogu repliki uruchom `bash standby-control.sh check`. Wklej do Managera tylko wiersz `DPM1|READY|…` i kliknij **Sprawdź**. Skrypt sprawdza odtwarzanie zmian i uprawnienia montażysty. Nie wykryje zmian, które nie dotarły do repliki. Na tym etapie replika nadal działa w trybie odczytu.
3. Po potwierdzeniu izolacji i uzyskaniu zgody administratora na ryzyko utraty ostatnich zmian wpisz nazwę projektu. Kliknij **Przygotuj polecenie**, a następnie **Przygotuj**.
4. Administrator uruchamia polecenie **tylko raz** w tym samym katalogu, przed upływem 10 minut. Skrypt ponownie sprawdza stan serwera i włącza zapis na tym samym woluminie.
5. Po sukcesie wklej tylko wiersz `DPM1|ACTIVE|…` i kliknij **Sprawdź potwierdzenie**. Wybierz **Uzupełnij profil** i [otwórz tunel SSH](#połączenie-po-przełączeniu). Manager wypełni profil bez hasła. Polecenia i zmianę połączenia w Resolve wykonujesz samodzielnie.

**Po błędzie lub utracie sesji przerwij i sprawdź oba serwery.** Pozostaw poprzedni serwer odizolowany. Nie powtarzaj aktywacji ani nie obchodź odmowy procedurą ręczną.

### Alternatywna procedura bez Managera

Na replice sprawdź stan. Dopiero po zgodzie administratora na możliwą utratę ostatnich zmian zakończ replikację w tym kierunku.

```sh
docker compose exec -T standby bash /opt/replication/promote.sh --primary-fenced --accept-possible-data-loss
```

Po błędzie przerwij. Tylko po potwierdzonym przełączeniu uruchom `writer.yml` z pakietu repliki, w tym samym katalogu, z tą samą nazwą projektu Compose i woluminem. Jeśli edytor narzucił nazwę projektu, użyj jej przez `-p` we wszystkich poleceniach Compose.

```sh
docker compose stop standby
docker compose -f writer.yml up -d --build --wait
```

### Połączenie po przełączeniu

Na stanowisku montażowym zastąp `backup-host` aliasem SSH i otwórz tunel.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

W profilu awaryjnym Managera użyj adresu `127.0.0.1`, portu `55432` i konta montażysty. Jako bazę połączenia podaj nazwę biblioteki. Połącz Resolve z przełączonym serwerem i sprawdź zapis projektu testowego. Skonfiguruj osobne kopie. Dawny serwer pozostaw odłączony do czasu odbudowy repliki z aktualnych danych.

## Zmiana konfiguracji z Managera

1. Wykonaj [kopię serwera](operacje.md#cały-serwer-z-kontami). Sprawdź nazwę projektu w Dockerze.
2. Wybierz **Konfigurator → Wczytaj pliki**. Otwórz oryginalny ZIP lub `compose.yml` z `.env` w tym samym katalogu. Dla pary zacznij od głównego serwera. Kliknij **Wczytaj replikę** i wskaż pasujący pakiet z `writer.yml`. Manager może odrzucić niepełne lub ręcznie zmienione zestawy.
3. Zapisz nowe pliki osobno. Manager zachowa nazwę projektu, wersję PostgreSQL, bibliotekę, katalog danych i obecne hasła. Porównaj je z działającą instalacją i [zaktualizuj ten sam projekt](operacje.md#aktualizacja).

Po zmianie katalogu kopii dotychczasowe archiwa zostaną w starym miejscu. Po zmianie portu zaktualizuj klientów, reguły sieci i pakiet repliki.

Jeżeli nie korzystasz z aplikacji dla Windows, zobacz [instalację ręczną](instalacja.md) lub [kreator Bash](para.md).

## Powrót na główny

**Tylko po pracy na zapasowym.** Sama przerwa w sieci wymaga jedynie sprawdzenia synchronizacji. Jeśli oba serwery przyjmowały zapisy, zatrzymaj procedurę i zachowaj obie wersje.

<details><summary>Administrator · powrót z przerwą w pracy</summary>

Dla pary z kreatora, na tym samym wydaniu PostgreSQL i architekturze, bez dodatkowych przestrzeni tabel. Wymaga oryginalnych plików i zgodnych haseł. Poniżej przykład dla PostgreSQL 16, Linuksa i woluminów Dockera. Każdy błąd oznacza przerwanie procedury.

1. Zamknij Resolve. Odizoluj oba serwery od klientów i zablokuj ich samoczynny start. Zachowaj stare dane i kopie. Na zapasowym przygotuj pusty, chroniony katalog na zaszyfrowanym nośniku. Zatrzymaj zapis i skopiuj wolumin.

   ```bash
   docker compose -f writer.yml stop standby &&
   id=$(docker compose -f writer.yml ps -a -q standby) &&
   test -n "$id" && test "$(docker inspect -f '{{.State.Status}}' "$id")" = exited &&
   docker cp -a "$id":/var/lib/postgresql/replica/. /secure/writer-copy/
   ```

2. Przenieś kopię na główny serwer. Sprawdź integralność, datę, wersję, uprawnienia i pochodzenie. Zachowaj oryginalne woluminy `backup-auth` oraz `panel-secrets` (jeśli włączono panel). Po utracie dysku przywróć je pod tymi samymi nazwami.

3. W Managerze wybierz **Konfigurator → Wczytaj pliki**. Wskaż główny ZIP, potem zapasowy. Kliknij **Powrót po awarii**. Zapisz oba nowe ZIP-y i rozpakuj je na właściwych serwerach w pustych katalogach. Nie zmieniaj nazw przez `-p`.

4. W nowym głównym katalogu przygotuj wolumin. Skrypt sprawdza zawartość kopii i hasła usług bez sieci. Nie uruchamia serwera dla klientów.

   ```bash
   bash restore.sh --both-fenced --verified-copy /secure/writer-copy
   ```

5. Po zgodzie administratora uruchom główny przy zablokowanym dostępie klientów. Poczekaj na `Exited (0)` usługi `backup-setup`.

   ```bash
   docker compose up -d --build --wait postgres &&
   docker compose up -d --build &&
   docker compose ps -a backup-setup
   ```

6. Sprawdź ostatnie edycje i konto montażysty. Wykonaj [kopię i próbę odtworzenia](operacje.md#próba-odtworzenia). Uruchom nowy zapasowy w jego katalogu.

   ```bash
   docker compose up -d --build --wait standby
   ```

Sprawdź synchronizację i zapis w Resolve, potem przywróć dostęp zespołu. Zachowaj nową parę ZIP-ów do kolejnej awarii. Starych instalacji nie uruchamiaj. Nie usuwaj współdzielonych woluminów haseł.

</details>
