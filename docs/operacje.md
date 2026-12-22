# Kopie i utrzymanie

[Project Server](../README.pl.md) · [English](operations.md)

Archiwum `.backup` obejmuje [jedną bibliotekę](#próba-odtworzenia). [Odbudowa serwera z kontami](odbudowa.md) wymaga kopii całego klastra PostgreSQL.

## Kopia biblioteki

Poniższe polecenia dotyczą biblioteki `studio` i roli `postgres`.

Po utworzeniu biblioteki w Resolve uruchom `docker compose ps -a backup-setup`. Stan `Exited (0)` oznacza, że usługa nadała dostęp do wszystkich bibliotek z listy kopii. Jeśli nadal czeka, sprawdź nazwy w `.env`.

W panelu WWW wybierz **Kopie zapasowe → Zrób kopię teraz** albo uruchom poniższe polecenie w katalogu serwera. Obie metody obejmują **wszystkie biblioteki z listy**.

```sh
docker compose exec -T pgbackups /backup.sh
```

Jeśli zadanie zgłosi błąd, przerwij. Plik `studio-checked.backup` może nadal zawierać poprzednią udaną kopię. Po zakończeniu zadania sprawdź datę i rozmiar archiwum.

```sh
docker compose exec -T pgbackups ls -lh /backups/last
```

Skopiuj sprawdzone archiwum do bieżącego katalogu. Jeśli masz już w nim plik `studio.backup`, wybierz inną nazwę docelową.

```sh
docker compose cp pgbackups:/backups/last/studio-checked.backup ./studio.backup
```

Przenieś kopię na inny, zabezpieczony nośnik. Na NAS-ie możesz też skopiować plik z datą z `BACKUP_DIR/last/`. Jeśli korzystasz z pgAdmin, wgraj wybrane archiwum przez **Tools → Storage Manager**. Katalog kopii jest niedostępny w kontenerze pgAdmin.

### Harmonogram i kilka bibliotek

Domyślnie serwer tworzy kopię biblioteki wskazanej w `RESOLVE_LIBRARY` o **02:30 UTC**. Przechowuje kopie dzienne przez 7 dni, tygodniowe przez 4 tygodnie i miesięczne przez 6 miesięcy.

- Żeby robić kopie o 04:30 czasu polskiego, ustaw `TZ=Europe/Warsaw` i `BACKUP_SCHEDULE='30 4 * * *'`. Wybierz godzinę, która występuje także w dniu zmiany czasu.
- Żeby objąć kopiami dwie biblioteki, ustaw `BACKUP_DATABASES=studio,dzwiek`. Wpisz pełną listę bez spacji. Jeśli dysk traktuje `studio` i `Studio` jak tę samą nazwę, usługa pominie obie i zgłosi konflikt. Pozostałe biblioteki mają osobne wyniki.

Po zmianie listy, katalogu lub harmonogramu wykonaj `docker compose up -d` dla całego projektu. Zachowaj jego nazwę, pliki Compose i aktywne profile. Gdy `backup-setup` zakończy pracę, zrób kopię i sprawdź wynik każdej biblioteki.

Po aktualizacji sprawdź wolne miejsce. Serwer usuwa zgodnie z harmonogramem tylko archiwa, które sam zarejestrował. Starsze pliki mogą zostać na dysku. Końcówki `-latest.backup` i `-checked.backup` są zarezerwowane dla usługi.

### Gdy zmieniło się źródło kopii

**Wstrzymaj zapisy.** Sprawdź nazwę projektu Compose, serwer, wolumin danych i katalog kopii. Zachowaj ostatnie poprawne kopie poza serwerem.

- **Zmieniła się instancja PostgreSQL.** Serwer wstrzymuje wszystkie kopie. Wolumin `backup-auth` przechowuje identyfikator klastra, a plik `.dpm-system` wiąże z nim katalog kopii. Przywróć właściwe ścieżki i uruchom cały projekt. Przy planowanej migracji użyj osobnego projektu Compose i pustego katalogu kopii.
- **Zmieniła się jedna biblioteka.** Ponowne utworzenie bazy pod starą nazwą nadaje jej nowy identyfikator. Serwer chroni dotychczasowe archiwa tej biblioteki przed nadpisaniem. Przywróć oryginał albo użyj dla nowej biblioteki innej nazwy lub osobnego katalogu kopii. Sprawdź wyniki pozostałych bibliotek.

Zachowaj ukryte pliki `.dpm-*` i woluminy usług. Nie kasuj ich w celu ominięcia blokady. Przy pierwszej aktualizacji starszej instalacji serwer tworzy znaczniki na podstawie podłączonych danych. Dlatego przed aktualizacją sprawdź źródło i ostatnio zapisane projekty. Starsze kopie bez znaczników sprawdź osobno.

## Automatyczne sprawdzanie kopii

Wbudowany panel WWW pokazuje harmonogram i strefę czasową, datę ostatniej kopii w UTC, jej rozmiar i wynik kontroli. Osobny kontener Unraid obsługuje tylko konta.

| Co widzisz w panelu | Co to oznacza |
| --- | --- |
| Sprawdzona | Usługa odczytała całe archiwum. [Sprawdź odtwarzanie](#próba-odtworzenia). |
| Odtworzona testowo | PostgreSQL odtworzył archiwum w tymczasowej bazie. Konta i uprawnienia do zapisu w Resolve wymagają osobnej weryfikacji. |
| Nieaktualna | Kopia jest starsza niż limit `BACKUP_MAX_AGE_HOURS` (domyślnie 36 godzin). Sprawdź ostatnie zadanie. |
| Usługa kopii nie odpowiada | `pgbackups` nie zgłasza się od ponad 90 sekund. Panel wstrzymał nowe zlecenia. Sprawdź `docker compose ps -a` oraz logi. |

Aby włączyć próbę po każdej kopii, ustaw `COMPOSE_PROFILES=verify` lub `COMPOSE_PROFILES=pgadmin,verify` i uruchom `docker compose up -d`. Usługa `backup-verify` odtwarza zaufane kopie w tymczasowej instancji PostgreSQL bez sieci. Zapewnij pamięć na całą rozpakowaną bibliotekę.

Jeśli zabraknie miejsca, zwiększ limity `RESTORE_TMP_SIZE` (domyślnie `1g`) i `RESTORE_MEMORY` (`1536m`). Przy aktywnym profilu `verify` wykonaj `docker compose up -d backup-verify`. Po restarcie usługa ponowi próbę dla tego samego archiwum. Sprawdź datę kopii i nazwę biblioteki przy wyniku.

## Powiadomienia opcjonalne

W pełnym repozytorium utwórz prywatny plik `secrets/notifications.json`. Ogranicz odczyt do właściciela i użytkownika kontenera o UID 10001.

- Dla Discorda lub innego webhooka HTTPS użyj `{"webhook":"https://example.invalid/hooks/example"}` z własnym adresem.
- Dla e-maila dodaj obiekt `smtp` z polami `host`, `port` (465), `username`, `password`, `sender` i `recipient`. Użyj SMTP przez TLS. Możesz skonfigurować sam e-mail lub oba kanały.

Poniższe polecenie dotyczy serwera z wbudowanym panelem. Dla podstawowej instalacji zamień pierwszy plik na `docker-compose.yml`.

```sh
docker compose -f davinci-resolve-project-server-with-manager.yml -f compose.notify.yml up -d backup-notify
```

Usługa co pięć minut sprawdza wyniki. Gdy stan się zmieni, wysyła komunikat bez nazw bibliotek. Żeby ją wyłączyć, powtórz polecenie z tymi samymi plikami, zastępując `up -d` przez `stop`.

## Próba odtworzenia

Przygotuj **osobny serwer testowy**. Użyj innego komputera lub wolnego adresu IP, innej nazwy projektu Compose i pustych katalogów na dane i kopie. Przed każdym poleceniem upewnij się, że pracujesz w katalogu testowej instalacji. **Przerwij po pierwszym błędzie.**

Przenieś zaufane archiwum `studio.backup` obok testowego pliku Compose. Ustaw `RESOLVE_LIBRARY=studio` w testowym `.env`. Uruchom sam PostgreSQL, żeby instalator panelu nie zmienił bazy podczas odtwarzania.

```sh
docker compose up -d --wait postgres
```

Kiedy serwer będzie gotowy, skopiuj archiwum do kontenera.

```sh
docker compose cp ./studio.backup postgres:/tmp/studio.backup
```

Utwórz pustą bazę.

```sh
docker compose exec -T postgres createdb -U postgres studio
```

**Jeśli baza już istnieje, zatrzymaj się.** Sprawdź serwer i wolumin. Wybierz wolną nazwę i zmień ją w `RESOLVE_LIBRARY` oraz w obu poleceniach bazodanowych. Import wykonaj dopiero po utworzeniu pustej bazy.

```sh
docker compose exec -T postgres pg_restore -U postgres -d studio --no-owner --no-acl --exit-on-error --single-transaction /tmp/studio.backup
```

Opcje `--no-owner` i `--no-acl` pomijają właścicieli i uprawnienia. W wariancie z panelem po odtworzeniu starszej kopii najpierw uruchom `docker compose up -d panel-setup resolve-panel` i zaczekaj na gotowość panelu. Następnie uruchom całość przez `docker compose up -d --build` i przydziel dostęp.

Na instancji testowej sprawdź w Resolve ostatnie zmiany i zapis z konta montażysty. Po weryfikacji usuń tymczasowe archiwum z kontenera.

## Cały serwer z kontami

Do odzyskania ról i rejestru kont użyj [procedury na wypadek awarii dysku](odbudowa.md). Administrator może też wykonać fizyczną kopię klastra narzędziami zgodnymi z główną wersją PostgreSQL.

Potrzebujesz konta z prawem replikacji i reguły replikacji w `pg_hba.conf`. Na zaufanej maszynie poza repozytorium podstaw adres serwera, login i pusty katalog.

```sh
pg_basebackup -h db.example.internal -U backup_operator -D studio-cluster -Fp -X stream -P -W
pg_verifybackup studio-cluster
```

Zaszyfruj kopię. Osobno zabezpiecz ustawienia Compose, `.env`, plik `panel/.env` lub wolumin `panel-secrets` oraz wolumin `backup-auth` i konfigurację spoza `PGDATA`. Bez hasła konta technicznego panel może nie połączyć się ponownie.

Odtwórz dane na zgodnej platformie, w nowym woluminie z tym samym układem `PGDATA`, właścicielem i główną wersją PostgreSQL. Sprawdź konta, dostęp przez grupy i odmowę dostępu do nieprzydzielonej biblioteki. [Dokumentacja PostgreSQL](https://www.postgresql.org/docs/18/continuous-archiving.html)

## Aktualizacja

W 0.6.0 PostgreSQL i usługa kopii korzystają ze wspólnego obrazu opartego na Debianie 13. Zachowaj dotychczasową wersję główną bazy. Jeśli używasz Managera, wczytaj oryginalny pakiet w wersji 0.10.0 i wygeneruj pliki dla każdego serwera. Przy parze wstrzymaj zapisy, zaktualizuj oba serwery i sprawdź replikację przed wznowieniem pracy. Odtwarzanie offline nadal korzysta z obrazu zapisanego z oryginalnym klastrem.

**Zmiana głównej wersji PostgreSQL wymaga migracji.** Przygotuj nową instancję i odtwórz bibliotekę z archiwum logicznego. Sprawdź zgodność z używaną wersją Resolve, zanim podłączysz zespół.

1. Sprawdź kopię i próbne odtworzenie. Zachowaj wariant Compose, nazwę projektu, ścieżki i woluminy, w tym `backup-auth`. **Nie używaj `down -v`.**
2. Sprawdź `BACKUP_DATABASES`. Domyślna lista wynika z `RESOLVE_LIBRARY`. Zmienna `POSTGRES_DB` wybiera początkową bazę PostgreSQL. Adresy WWW ustaw osobno. Jeśli korzystasz z pgAdmin, zachowaj `pgadmin` na liście `COMPOSE_PROFILES`.
3. W obrębie tej samej głównej wersji PostgreSQL wykonaj `docker compose config --quiet`, a po powodzeniu `docker compose up -d --build`. Przy osobnym panelu zachowaj oba argumenty `-f`. Usługa `backup-setup` tworzy konto `dpm_backup_reader` i nadaje mu prawo odczytu wskazanych bibliotek.
4. Po aktualizacji zaloguj się ponownie. Zrób świeżą kopię i sprawdź odtwarzanie.

## Gdy coś nie działa

### Biblioteka zniknęła po aktualizacji

Wstrzymaj zapisy. Sprawdź adres, nazwę projektu Compose, wersję PostgreSQL i wolumin. **Nie twórz pustej bazy pod starą nazwą.** Jeśli zostały uprawnienia do poprzedniej biblioteki, instalator zatrzyma rejestrację. Sprawdź z administratorem oryginalną bazę i przypisane konta.

### Resolve i panel WWW

| Objaw | Co sprawdzić |
| --- | --- |
| Drugi komputer nie łączy się z bazą | Sprawdź [adres LAN lub VPN](instalacja.md#resolve-na-drugim-komputerze), zaporę i port 5432. |
| Panel wciąż czeka na bibliotekę | Porównaj nazwę w Resolve z `RESOLVE_LIBRARY`. Sprawdź `docker compose logs --tail 30 panel-setup`. |
| Zmiana hasła w `.env` nie działa | Na istniejącej bazie najpierw zmień hasło roli w PostgreSQL. Potem uaktualnij konfigurację. |

W panelu adres `/livez` sprawdza sam proces. Adresy `/readyz` i `/healthz` sprawdzają też połączenie z bazą i rejestrację biblioteki.

### Kopia nie powstała

Przy kilku bibliotekach sprawdź wynik każdej z nich. Komunikat **Wykonano 1 z 2 kopii** oznacza, że tylko jedna ma nowe archiwum. Etykieta **Poprzednia kopia** dotyczy ostatniego udanego zadania dla tej biblioteki.

Przy stanie **Biblioteka zajęta** zadanie po 5 sekundach oczekiwania na blokadę przechodzi do następnej biblioteki. Ponów kopię po zwolnieniu blokady. W pozostałych przypadkach sprawdź `docker compose logs --tail 30 pgbackups`, nazwy bibliotek, miejsce na dysku i obsługę dowiązań twardych.

Jeśli panel nie pokazuje terminu kolejnej kopii, sprawdź `BACKUP_SCHEDULE` i `TZ`. Błędna data, godzina lub brak strefy w obrazie wyłącza harmonogram. Nadal możesz wykonać kopię ręcznie. Po korekcie uruchom `docker compose up -d` i sprawdź termin w panelu.

Przed udostępnieniem fragmentów logów usuń nazwy osób, projektów, adresy i sekrety.
