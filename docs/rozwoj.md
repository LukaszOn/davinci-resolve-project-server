# Prywatna praca w publicznym repozytorium

[Project Server](../README.pl.md) · [English](development.md)

Projekty klientów, nagrania i kopie baz trzymaj poza repozytorium. Na robocze notatki możesz użyć ignorowanego katalogu `local/`. Zmiany w śledzonych plikach mogą trafić na GitHub. Nie wklejaj do nich prawdziwych danych nawet na próbę.

## Ochrona lokalnej kopii

Po sklonowaniu zainstaluj [Gitleaks 8](https://github.com/gitleaks/gitleaks/releases). Z katalogu projektu uruchom raz

```sh
python scripts/privacy.py --install
```

Jeśli Gitleaks nie jest w PATH, dopisz `--scanner "ścieżka do programu"`. Skrypt instaluje lokalną kopię kontroli w `.git/hooks`. Nie zastępuje istniejących hooków. Każdy nowy klon wymaga własnej instalacji.

Opcjonalnie dodaj do `.git/dpm-private-terms` własne nazwy i adresy, po jednym w wierszu w UTF-8. Lista zostaje w danej kopii Git. Aktualna wersja kontroli sprawdza te fragmenty bez rozróżniania wielkości liter. Nie wpisuj tam haseł. Starsze kopie skryptów w `.git/hooks` wymagają osobnej aktualizacji.

- **Przed commitem** Git sprawdza listę plików przeznaczonych do publikacji i skanuje wybrane zmiany.
- **Przed pushem** sprawdza także pośrednie commity. Usunięcie sekretu w kolejnym commicie nie usuwa go z historii.
- Gdy dodajesz publiczny plik, wpisz jego dokładną ścieżkę w [public-files.txt](../scripts/public-files.txt). Dla nowego pliku obrazu zaktualizuj właściwy `.dockerignore`.

Ochrona nie rozpozna każdej prywatnej informacji. Wybieraj pliki pojedynczo, sprawdzaj treść zmian i używaj [adresu noreply GitHuba](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address). Nie publikuj surowych logów ani wyniku `docker compose config` z hasłami. Jeśli sekret trafił do sieci, natychmiast go unieważnij i wymień.

## Przed publikacją

W środowisku wirtualnym Pythona 3.12 zainstaluj zależności przez `python -m pip install -r panel/requirements.txt`. Sprawdź lokalnie

```sh
python scripts/compose.py --check
python -m unittest discover -s tests -v
git status --short
git diff --cached --stat
git diff --cached
```

Edytuj szablony w `deployment/`. Po zmianie uruchom `python scripts/compose.py`. Katalog `panel/app/` zawiera interfejs i dostęp do rejestru. Skrypty SQL pozostają w `panel/sql/` ze względu na zgodność z instalatorem.

## Aktualizacja konfiguratora

Uruchom `python scripts/desktop.py` w sprawdzonej, czystej kopii. Porównaj `dist/ServerTemplates.json` z `engine/ServerTemplates.json` w pakiecie źródłowym Managera 0.10.0. Przenieś wyłącznie sprawdzony katalog szablonów. Zbuduj aplikację i uruchom testy kreatora LAB oraz próbę bazy zgodnie z jej README. Starszy Manager 0.9.7 używa `dotnet run --project tests/Configurator.csproj -c Release`. Wygenerowane paczki serwerów i pliki środowiska są prywatne.

## Przygotowanie wydania

Na `main` uruchom najpierw **Build PostgreSQL runtime** z nowym numerem wersji, np. `0.6.0`. Na podstawie `runtime/postgres.tsv` proces buduje PostgreSQL 16–18 dla AMD64 i ARM64. Sprawdza poprawkę XML i testuje każdy obraz przed utworzeniem wspólnego tagu. Zaktualizuj wersję w szablonach Compose i replikacji, odtwórz oba katalogi szablonów i uruchom testy.

Ustaw wersję obrazu Unraid w `templates/davinci-project-manager.xml`. W GitHub Actions wybierz **Check or publish a release** na `main`. Podaj istniejący tag, np. `v0.6.0` lub `v0.6.0-rc.3`. Zostaw potwierdzenie puste do próby bez publikowania.

Zadanie publikacji tworzy szkic wydania. Dla tagów RC dodatkowo zaznacza opcję wydania przedpremierowego. Przed publikacją sprawdź załączniki, dodaj pakiety Managera i uzupełnij sumy kontrolne. Obrazy panelu i instalatora korzystają z jednego publicznego pakietu GHCR. Tag instalatora ma końcówkę `-deployment`. Plik Compose z wydania wskazuje obraz przez jego skrót.

Po sprawdzeniu wyników wpisz `PUBLISH v0.6.0`, podstawiając dokładny tag. Workflow sprawdza pochodzenie commita, testuje instalację i odtworzenie, skanuje kod i obrazy, a następnie wysyła wersjonowane obrazy do GHCR. Pierwsze wydanie może wymagać ustawienia publicznej widoczności pakietów przed ponowieniem publikacji. Do wydania trafiają pliki Compose, licencje, raporty i spis składników CycloneDX każdego publikowanego obrazu oraz `SHA256SUMS`. Przed publikacją oceń wyniki skanów i obowiązki udostępnienia źródeł.

Generator czyta szablony ze wskazanego commita. Do lokalnej próby w czystej kopii użyj `python scripts/compose.py --release PEŁNY_SHA --image-digest sha256:SUMA_OBRAZU`. Katalog `dist/` musi być pusty. Nie publikuj katalogu roboczego.
