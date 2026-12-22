# Serwer główny i zapasowy

[Project Server](../README.pl.md) · [English](pair.md)

**Tylko do prób na dwóch nowych serwerach.** Na głównym pracujesz w Resolve. Zapasowy pobiera zmiany i czeka na decyzję administratora. Ostatnie zapisy mogą dotrzeć z opóźnieniem. Usunięcia też się replikują, więc zachowaj [osobną kopię poza serwerem](odbudowa.md).

Masz już bibliotekę na serwerze? Zachowaj jej konfigurację. [Sprawdź odtwarzanie](operacje.md) i przetestuj nową parę oddzielnie. [Ręczna konfiguracja Compose](replikacja.md) to osobny wariant. Nie łącz jego poleceń z kreatorem.

## 1. Przygotuj dwa pakiety

Potrzebujesz dwóch hostów Linux o tej samej architekturze, lokalnego Dockera z aktualnym Compose i szyfrowanego VPN ze stałymi adresami IPv4. Ogranicz dostęp do portu 5432 do zaufanych urządzeń. Kreator pozostawia VPN i zaporę bez zmian.

W prywatnym katalogu na Linuksie z Bash i GNU tar rozpakuj projekt. Uruchom `bash replication/pair.sh pl`. Podaj adres głównego serwera w VPN, adres repliki widoczny przez PostgreSQL, wersję PostgreSQL (16–18), nazwę biblioteki i login montażysty. Jeśli Docker podmienia adres repliki na adres wspólnej bramy, przerwij i sprawdź trasę oraz NAT.

W `private/resolve-pair/` znajdziesz dwa katalogi i dwa archiwa. Prześlij przez SSH na każdy serwer wyłącznie jego archiwum. **Oba zawierają hasło do pobrania wszystkich baz i kont.** Hasło administratora jest tylko w pakiecie głównym. Zabezpiecz cały katalog, także po rozpakowaniu. Nie publikuj go. Zachowaj pliki `pair.id` i katalogi wdrożeniowe, aby ponownie użyć tych samych woluminów.

## 2. Uruchom serwer główny

Na każdym hoście użyj pustego, prywatnego katalogu. Po błędzie przerwij. Polecenie `check` sprawdza pliki Compose i wybór lokalnego Dockera. Połączenie między hostami sprawdzisz za chwilę.

```sh
tar -xzf primary.tar.gz
cd primary
bash server.sh check
bash server.sh start
```

W Resolve wybierz **Project Manager → Network → Add Project Library → Create**. Podaj nazwę biblioteki z kreatora, adres VPN głównego serwera, login `postgres` i hasło z `POSTGRES_PASSWORD` w `primary.env`. Po utworzeniu biblioteki może zakończyć się konfiguracja codziennych kopii.

Utwórz zwykłe konto montażysty o loginie z kreatora, z hasłem SCRAM i prawem zapisu do tej biblioteki. Możesz użyć [desktopowego Managera](instalacja.md#połączenie-z-desktopowym-managerem) i jego kreatora zarządzania kontami. Jeśli używasz domyślnej konfiguracji bez certyfikatu, wybierz **TLS opcjonalny** wyłącznie w zaufanym, szyfrowanym VPN lub tunelu SSH. Samo podanie loginu w kreatorze pary nie tworzy konta. Sprawdź zapis projektu testowego jako montażysta.

## 3. Uruchom serwer zapasowy

```sh
tar -xzf standby.tar.gz
cd standby
bash server.sh check
bash server.sh seed
bash server.sh status
```

`seed` uruchom raz na pustym woluminie. Pobiera dane i weryfikuje je przed startem. Replika nie wystawia portu. Do kolejnych uruchomień obu serwerów służy `bash server.sh start` w odpowiednim katalogu. Po przerwanym pobieraniu zachowaj wolumin i sprawdź przyczynę błędu.

Wpisz `bash server.sh status` na obu hostach. Na zapasowym oczekuj `standby_streaming`. Na głównym sprawdź `streaming_clients=1` i `reply_recent=true`. Po zapisie projektu testowego `sender_gap_bytes` powinno wrócić do zera. Przy dłuższej przerwie obserwuj `slot_bytes_left`. Domyślny limit dziennika dla slotu to 1 GB, więc czas na nadrobienie zmian zależy od liczby zapisów. Po utracie slotu może być konieczna odbudowa repliki. [Diagnostyka i powiadomienia](replikacja.md#3-jak-sprawdzić-czy-zmiany-docierają).

## 4. Awaria wymagająca decyzji administratora

**Utrata połączenia nie wystarcza do przełączenia.** Zamknij projekty na wszystkich stanowiskach. Przy planowanej próbie zatrzymaj zapisy, sprawdź synchronizację i wykonaj kopię. Odizoluj dawny serwer główny od klientów i zablokuj jego ponowne uruchomienie. Jeśli nie możesz tego potwierdzić, przerwij.

Na zapasowym sprawdź `bash server.sh status`. Dopiero gdy administrator potwierdzi izolację i zaakceptuje możliwą utratę ostatnich zmian, może zakończyć replikację w tym kierunku.

```sh
bash server.sh promote --primary-fenced --accept-possible-data-loss
```

Po błędzie przerwij i sprawdź obie bazy. Wyłącznie po potwierdzeniu przełączenia włącz dostęp do zapisu.

```sh
bash server.sh writer
```

Na stacji montażowej zastąp `backup-host` aliasem SSH serwera zapasowego. Zostaw tunel otwarty.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:55432:127.0.0.1:55432 backup-host
```

W profilu awaryjnym Managera wpisz `127.0.0.1`, port `55432`, login montażysty i **nazwę biblioteki jako bazę startową**. Tryb awaryjny dopuszcza tylko to konto i tę bibliotekę. W Resolve sprawdź oddzielnie połączenie z biblioteką przez tunel i zapis projektu testowego.

Uruchom kopie na nowym serwerze. Stary pozostaw odłączony. Zachowaj jego dane i przygotuj świeżą replikę z aktualnego serwera. Powrót wymaga kolejnej decyzji administratora.
