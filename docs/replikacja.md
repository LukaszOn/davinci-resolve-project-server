# Serwer zapasowy z ręcznym przełączeniem

[Project Server](../README.pl.md) · [English](replication.md)

Oba pakiety przygotujesz w [Managerze](kreator.md) lub [kreatorze Bash](para.md). Poniższe polecenia dotyczą wyłącznie konfiguracji ręcznej.

**Wariant do prób na dwóch nowych serwerach.** Serwer główny przyjmuje zapisy. Drugi odbiera zmiany i pozostaje tylko do odczytu. Po utracie połączenia czeka na decyzję administratora. Ostatnie zapisy mogą nie zdążyć dotrzeć.

Masz już bibliotekę? Zachowaj obecną konfigurację i [sprawdź kopię](operacje.md). Nie stosuj tych plików do istniejących danych. Do lokalnej próby wystarczy Docker z aktualnym Compose i Python. Test tworzy tymczasowe bazy w odizolowanej sieci, sprawdza przerwę i przełączenie, po czym je usuwa. Wybierz 16, 17 lub 18.

```sh
python tests/replication.py 16
```

## Przygotowanie

- Na obu maszynach użyj pełnego repozytorium i takiej samej wersji PostgreSQL oraz architektury procesora. Polecenia wykonuj w Bash z katalogu projektu. W nowej sesji ponownie zdefiniuj odpowiednią funkcję. Po błędzie przerwij.
- Połącz hosty szyfrowanym VPN. Ogranicz dostęp do portu 5432 do zaufanych urządzeń. Sam adres prywatny nie zapewnia szyfrowania. Weryfikuj trasę i adres źródłowy po przejściu przez Dockera. Wspólna brama NAT wymaga osobnego ograniczenia dostępu.
- W menedżerze haseł wygeneruj osobne 32 losowe bajty zapisane jako 64 znaki szesnastkowe. Wpisz ten sam sekret jako `REPLICATION_PASSWORD` w prywatnym pliku każdego hosta. Ogranicz odczyt plików do właściciela. Konto `dpm_replica` może pobrać **wszystkie bazy i role**.
- Zachowaj niezależne kopie. Replika powiela też usunięcia. Osobno zabezpiecz konfigurację, reguły dostępu i sekrety panelu. Późniejsze zmiany plików konfiguracji nie przechodzą z dziennikiem bazy.

## 1. Nowy serwer główny

Przygotuj [zwykły plik .env](../README.pl.md) bez `COMPOSE_FILE`. Ustaw `POSTGRES_BIND_IP` na adres IPv4 interfejsu VPN serwera głównego i dodaj `STANDBY_VPN_IP` z pojedynczym adresem repliki widocznym przez PostgreSQL. Dodaj sekret. Pozostaw puste ścieżki danych i kopii. Używaj tej samej pary plików Compose przy każdym uruchomieniu.

```sh
resolve_primary() {
  docker compose -p resolve-primary --env-file .env \
    -f davinci-resolve-project-server.yml -f replication/primary.yml "$@"
}
python scripts/doctor.py -f davinci-resolve-project-server.yml -f replication/primary.yml
resolve_primary up -d --wait postgres
resolve_primary up -d
```

Utwórz bibliotekę i przygotuj zwykłe konto montażysty z prawem zapisu i hasłem SCRAM. Sprawdź zapis w Resolve oraz odtworzenie niezależnej kopii. Reguła replikacji powstaje tylko przy pierwszym uruchomieniu. Późniejsza edycja adresu lub hasła w pliku nie zmieni ustawień bazy.

## 2. Nowy serwer zapasowy

Utwórz osobny plik `.env.standby`. Wpisz zgodne `POSTGRES_VERSION`, `POSTGRES_USER` i `RESOLVE_LIBRARY`, adres głównego hosta jako `PRIMARY_VPN_IP`, sekret replikacji oraz login montażysty jako `EMERGENCY_LOGIN`. Użyj prostej nazwy z małych liter, cyfr i podkreśleń, zaczynającej się od litery. Hasło administratora zostaje na pierwszym serwerze.

```sh
resolve_replica() {
  docker compose -p resolve-backup --env-file .env.standby -f replication/standby.yml "$@"
}
resolve_replica run --rm --no-deps -T standby seed
resolve_replica up -d --wait --wait-timeout 90 standby
```

`seed` tworzy i sprawdza pierwszą kopię na pustym woluminie. Przy kolejnych uruchomieniach pomijaj ten krok. Replika nie udostępnia portu. W razie przerwanej inicjalizacji zachowaj wolumin i sprawdź przyczynę.

## 3. Jak sprawdzić, czy zmiany docierają

Na głównym serwerze sprawdź liczbę połączeń i opóźnienie.

```sh
resolve_primary exec -T -u postgres postgres sh /opt/replication/status.sh
```

Na zapasowym sprawdź stan odbiornika.

```sh
resolve_replica exec -T -u postgres standby sh /opt/replication/status.sh
```

Oczekuj `streaming_clients=1`, `reply_recent=true` i `standby_streaming`. Po zapisie projektu testowego potwierdź, że `sender_gap_bytes` wraca do zera. Wiek ostatniej transakcji może rosnąć podczas bezczynności. Zero w `received_not_replayed_bytes` oznacza wyłącznie brak lokalnej kolejki. Monitoruj stan kontenera również wtedy, gdy nikt nie pracuje.

Przy `standby_disconnected` sprawdź VPN, logi obu stron i [kolejność reguł dostępu](https://www.postgresql.org/docs/16/auth-pg-hba-conf.html). Domyślne `WAL_KEEP_SIZE=256MB` oznacza minimalną ilość przechowywanego dziennika. Dobierz ją do tempa zapisów i monitoruj dysk. Nowe instalacje korzystają ze stałego slotu `dpm_standby`. `SLOT_WAL_LIMIT=1GB` ogranicza retencję dla slotu w punktach kontrolnych. Zajętość dysku może przekroczyć tę wartość. Po długiej przerwie slot może utracić ważność. Wtedy potrzebna jest [nowa kopia początkowa](https://www.postgresql.org/docs/16/warm-standby.html) na nowym woluminie.

### Dłuższe przerwy i powiadomienia

Opcjonalnie w nowych instalacjach dopisz `-f replication/archive-primary.yml` do poleceń głównego serwera i `-f replication/archive-standby.yml` do poleceń repliki. Ustaw `WAL_ARCHIVE_DIR` na obu hostach. Wskaż to samo chronione archiwum przeznaczone wyłącznie dla tego klastra, z prawem zapisu dla PostgreSQL na źródle i tylko do odczytu na replice. Nośnik musi obsługiwać dowiązania twarde i operacje atomowe. Zaplanuj retencję, kontrolę miejsca i usuwanie starych segmentów. Przykład sam ich nie usuwa. Niedostępne archiwum może zapełnić dysk źródła. Po utracie ważności slotu sprawdź przyczynę i odtwórz slot przed wznowieniem transmisji. Nie mieszaj archiwów różnych instalacji.

Na hoście z Pythonem i Dockerem podstaw nazwę kontenera. Dopiero po przygotowaniu [prywatnych powiadomień](operacje.md) dodaj `--watch secrets/notifications.json`. Proces sprawdza stan co minutę, wysyła stan początkowy i zmiany. Zapewnij mu automatyczny start i monitoruj dostępność całego hosta z zewnątrz. Kontrola źródła zakłada nowy slot z limitem.

```sh
python3 replication/monitor.py standby resolve-backup-standby-1
python3 replication/monitor.py primary resolve-primary-postgres-1
```

## 4. Przełączenie wyłącznie przez administratora

1. Zamknij projekty na wszystkich stanowiskach. Przy planowanej próbie zatrzymaj zapisy i potwierdź synchronizację. Zachowaj kopię.
2. **Odłącz stary serwer od klientów i zablokuj jego ponowne uruchomienie.** Sama utrata łączności tego nie potwierdza. Jeśli nie możesz potwierdzić izolacji albo oszacować ryzyka utraty danych, przerwij.
3. Na zapasowym sprawdź stan. Dopiero po akceptacji ryzyka wykonaj poniższą komendę. Jest nieodwracalna dla bieżącego kierunku replikacji. Skrypt nie jest w stanie sprawdzić fizycznego odcięcia drugiego hosta.

```sh
resolve_replica exec -T standby bash /opt/replication/promote.sh \
  --primary-fenced --accept-possible-data-loss
```

Przy błędzie sprawdź oba serwery. Po potwierdzeniu przełączenia uruchom tryb awaryjny na tym samym woluminie. Zachowaj identyczną nazwę projektu Compose.

```sh
resolve_replica stop standby
docker compose -p resolve-backup --env-file .env.standby -f replication/writer.yml up -d --wait
```

Tryb awaryjny dopuszcza przez TCP jedno wskazane konto do jednej biblioteki. Port jest dostępny na hoście zapasowym pod `127.0.0.1:55432`. Na stacji montażowej zastąp `backup-host` własnym aliasem SSH i otwórz tunel.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

W aplikacji **Project Manager for DaVinci Resolve** wybierz profil awaryjny z adresem `127.0.0.1`, portem `55432` i kontem montażysty. Jako bazę startową wpisz nazwę biblioteki. Sprawdź otwarcie i zapis projektu testowego. Aplikacja wybiera połączenie. Nie przekazuj jej uprawnień do przełączania bazy, Dockera ani MCP.

Włącz osobno kopie na nowym serwerze. Tryb awaryjny nie uruchamia panelu ani harmonogramu. Pozostaw dawny serwer odłączony, zachowaj jego dane i przygotuj świeżą replikę aktualnego serwera. [Powrót zaplanuj jako kolejne kontrolowane przełączenie](https://www.postgresql.org/docs/16/warm-standby-failover.html).
