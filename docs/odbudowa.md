# Odtworzenie po awarii dysku

[Project Server](../README.pl.md) · [English](recovery.md)

**Zanim dysk ulegnie awarii**, zachowaj pełny ZIP Project Server z katalogiem `recovery/` i osobno zabezpiecz prywatną kopię. Jeśli działa już serwer awaryjny z nowszymi zapisami, odbuduj z niego replikę. Nie uruchamiaj drugiego serwera do zapisu.

## 1. Przygotuj prywatną kopię

Wymagany jest lokalny Docker, Compose i Python 3.10+. Obsługiwany jest główny serwer z oficjalnym obrazem PostgreSQL 16–18, standardowym układem, lokalnym dostępem administratora, bez dodatkowych przestrzeni tabel i z wewnętrznym plikiem dostępu. Użyj nazwy własnego kontenera i nowego katalogu na zamontowanym, szyfrowanym nośniku poza serwerem. Sprawdź najpierw, czy nośnik jest zamontowany. Zapewnij w kontenerze miejsce na tymczasową kopię całej bazy w `/tmp`. Kopiuj poza godzinami największej pracy.

```sh
python3 recovery/recover.py save resolve_pgsql /secure/offsite/resolve-01 --offline
```

Opcja `--offline` dołącza rzeczywisty obraz źródłowy. Katalog zawiera też bazę z rolami i danymi uwierzytelniania, sumy SHA-256 i narzędzie odtworzeniowe. **Nie publikuj tego katalogu. Kopia nie jest automatycznie szyfrowana.** Zachowuj kilka datowanych wersji. To kopia z chwili jej wykonania. Nadal wykonuj codzienne kopie bibliotek.

Osobno chroń ustawienia Compose, hasła, woluminy panelu i kopii, ustawienia VPN i reguły sieci. Do uruchomienia panelu i pozostałych usług mogą być potrzebne dodatkowe obrazy. Narzędzie nie odtwarza całego systemu Unraid.

## Wariant szyfrowany dla Unraida bez Pythona

Zamiast kroku 1 możesz użyć Bash, lokalnego Dockera i OpenSSL 3 z obsługą CMS oraz AES-256-GCM. Zachowaj wymagania dotyczące źródła i wolnego miejsca w `/tmp`. Najpierw przetestuj procedurę poza produkcją. Polecenia zakładają Linux i uruchamianie z głównego katalogu zestawu. Po błędzie przerwij.

**Na osobnym zaufanym komputerze** przygotuj klucz, ustaw silne hasło w oknie OpenSSL i zapisz wyświetlony odcisk SHA-256. Katalog docelowy ma być nowy. Zachowaj dwie chronione kopie klucza i osobno hasło. Utrata klucza lub hasła uniemożliwi odszyfrowanie.

```sh
bash recovery/portable.sh keys /secure/resolve-keys
```

**Na źródło** przenieś tylko plik publiczny `recovery.crt`. Zestaw skryptów przechowuj w miejscu niedostępnym do zapisu dla innych użytkowników. Wskaż nazwę kontenera i ścieżkę do certyfikatu. W poniższym przykładzie katalog `/mnt/offsite` musi być zamontowanym, osobnym nośnikiem z wystarczającą ilością miejsca na bazę i obraz. Podaj zapisany wcześniej odcisk, bez spacji. Użyj nowej nazwy zestawu przy każdym zapisie.

```sh
read -r -p 'SHA-256: ' fingerprint
mountpoint -q /mnt/offsite && bash recovery/portable.sh save resolve_pgsql /secure/recovery.crt "$fingerprint" /mnt/offsite/resolve-01
```

Chroń trzy pliki `.cms` przed utratą i podmianą. Na nośnik trafiają zaszyfrowane pliki. Wewnątrz kontenera tymczasowo powstaje jawna kopia. Podczas awarii lub przerwania procesu może pozostać w `/tmp`. Obraz zawiera oprogramowanie PostgreSQL. Nadal wykonuj osobne kopie bibliotek.

**Na odizolowanym komputerze do odtworzenia** użyj zaufanej kopii zestawu i chronionego, pustego miejsca na rozszyfrowane dane. OpenSSL może poprosić o hasło trzy razy. Używaj tylko archiwów o znanym pochodzeniu. Każdy, kto ma certyfikat publiczny, mógłby przygotować inny archiwalny zestaw. Nie wczytuj nieznanych obrazów Dockera. Po błędzie nie otwieraj częściowych plików.

```sh
bash recovery/portable.sh open /mnt/offsite/resolve-01 /secure/resolve-keys /secure/offsite/resolve-01
```

Dalej wykonaj krok 2 z Pythonem 3.10+ na komputerze do odtworzenia. Wypróbuj to przed awarią. Zweryfikuj konta, uprawnienia i projekt w Resolve.

## 2. Sprawdź odtworzenie na nowym hoście

Użyj zgodnej architektury procesora, zaufanego zestawu i kopii z bezpiecznego nośnika. Sumy wykrywają uszkodzenia. Nie uwierzytelniają autorstwa. Z katalogu rozpakowanego zestawu wykonaj

```sh
python3 recovery/recover.py restore /secure/offsite/resolve-01 --load-image
```

Narzędzie sprawdzi sumy, załaduje obraz i utworzy **nowy wolumin**. Sprawdzi zawartość przez `pg_verifybackup`, uruchomi PostgreSQL bez sieci, wykona zapytanie i zatrzyma serwer. Po błędzie nie używaj częściowej kopii. Po sukcesie zachowaj trzy wypisane ustawienia wraz z nazwą woluminu.

Nowe zestawy zawierają znacznik ukończenia `.dpm-recovery` na odtworzonym woluminie. Plik `recovery/volume.yml` sprawdza jego zgodność z nazwą woluminu, obrazem, wersją i kontem. Przy błędzie zachowaj źródło, sprawdź ustawienia i w razie potrzeby ponów odtworzenie do nowego woluminu. Nie usuwaj znacznika. Starsze zestawy bez niego wymagają ręcznego porównania ustawień.

## 3. Uruchom po decyzji administratora

Najpierw odizoluj stare źródło i sprawdź, czy inna maszyna nie przejęła zapisów. W nowym prywatnym pliku `.env.recovered` zapisz trzy ustawienia z poprzedniego kroku, oryginalne `POSTGRES_USER` i `POSTGRES_PASSWORD` oraz `POSTGRES_BIND_IP=127.0.0.1`. Zmiana hasła w pliku nie resetuje hasła w odtworzonej bazie. Sprawdź, czy port 5432 jest wolny.

```sh
docker compose -p resolve-recovered --env-file .env.recovered -f davinci-resolve-project-server.yml -f recovery/volume.yml config --quiet
docker compose -p resolve-recovered --env-file .env.recovered -f davinci-resolve-project-server.yml -f recovery/volume.yml up -d --wait postgres
```

Sprawdź konta, uprawnienia oraz odczyt i zapis projektu testowego w Resolve. Następnie przywróć kopie, dostęp przez VPN oraz [replikację](replikacja.md) z nowej kopii początkowej. Stare sloty nie wchodzą w skład fizycznej kopii. Przed przywróceniem pracy zespołu przetestuj wszystkie usługi.

## Próba bez danych użytkownika

W pełnym repozytorium polecenie poniżej wykorzystuje tymczasowe kontenery i sztuczne dane. Wybierz 16, 17 lub 18.

```sh
python3 tests/recovery.py 16
```
