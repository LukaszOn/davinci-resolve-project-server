# Project Server for DaVinci Resolve

[English](README.md) · [0.6.0](CHANGELOG.md) · [Pobierz](https://github.com/LukaszOn/davinci-resolve-project-server/releases/tag/v0.6.0) · [Aktualizacja](docs/operacje.md#aktualizacja)

Biblioteki sieciowe DaVinci Resolve na PostgreSQL 16–18. Docker Compose uruchamia bazę i usługę kopii, która dla każdej biblioteki tworzy osobne archiwum i sprawdza jego odczyt. W opcjonalnym panelu WWW możesz zarządzać kontami, uprawnieniami i kopiami.

<a id="start-na-jednym-komputerze"></a>

## Uruchom nowy serwer

Serwer działa na Linux AMD64 i ARM64. Poniższe polecenia dotyczą `docker-compose.yml` z repozytorium. Pakiety z [konfiguratora Managera](docs/kreator.md) mają własne instrukcje w `START.txt`.

Skopiuj `.env.example` do `.env` i ustaw `POSTGRES_PASSWORD`. Domyślne wartości to `POSTGRES_VERSION=18` i `RESOLVE_LIBRARY=studio`. Jeśli potrzebujesz [panelu WWW lub pgAdmin](docs/instalacja.md#opcje-nowego-serwera), włącz je przed pierwszym startem.

Nazwy, ścieżki i harmonogram możesz sprawdzić poleceniem `python scripts/doctor.py` (Python 3.10+).

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps postgres
```

<a id="tworzenie-biblioteki"></a>

## Biblioteka w Resolve

Gdy `postgres` ma status `healthy`, w **Network → Add Project Library → Create** utwórz bibliotekę o nazwie z `RESOLVE_LIBRARY`.

| Pole | Domyślna instalacja |
| --- | --- |
| Name | `studio` |
| Location | `127.0.0.1` |
| Username | `postgres` |
| Password | Hasło bazy z `.env` |

<a id="dołącz-do-biblioteki-zespołu"></a>

Serwer domyślnie nasłuchuje tylko lokalnie. Przed podłączeniem innych stanowisk przez **Connect** [skonfiguruj adres LAN lub VPN i uprawnienia](docs/instalacja.md#resolve-na-drugim-komputerze).

## Kopie zapasowe

Domyślnie kopie powstają codziennie o **02:30 UTC**. Usługa `backup-setup` czeka na bibliotekę z `RESOLVE_LIBRARY`. Jeśli ustawisz `BACKUP_DATABASES`, czeka na wszystkie biblioteki z tej listy.

```sh
docker compose ps -a backup-setup
```

Gdy `backup-setup` zakończy się statusem `Exited (0)`, możesz wykonać kopię ręcznie.

```sh
docker compose exec -T pgbackups /backup.sh
```

Przy domyślnych ustawieniach ostatnią sprawdzoną kopię znajdziesz w `backups/last/studio-checked.backup`. Instalacja z wbudowanym panelem korzysta z [woluminu Dockera](docs/operacje.md#kopia-biblioteki).

Po błędzie plik może nadal zawierać poprzednią kopię. Sprawdź datę archiwum. Odtwarzanie możesz przetestować [na osobnej instancji](docs/operacje.md#próba-odtworzenia) lub [automatycznie po każdej kopii](docs/operacje.md#automatyczne-sprawdzanie-kopii).

<a id="unraid-community-apps"></a>

## Administracja

- [Instalacja na NAS-ie](docs/instalacja.md#instalacja-z-jednego-pliku) i [panel na Unraidzie](docs/instalacja.md#unraid-community-apps)
- [Harmonogram, retencja i kopie kilku bibliotek](docs/operacje.md#harmonogram-i-kilka-bibliotek)
- [Replikacja](docs/kreator.md#3-sprawdź-replikację) i [odbudowa po awarii dysku](docs/odbudowa.md)
- [Rozwiązywanie problemów](docs/operacje.md#gdy-coś-nie-działa) i [zgłaszanie błędów](https://github.com/LukaszOn/davinci-resolve-project-server/issues/new/choose)

Projekt bazuje na [pracy Elliota Matsona](https://github.com/elliotmatson/Docker-Davinci-Resolve-Project-Server) i jest niezależny od Blackmagic Design. [Licencja MIT](LICENSE) · [Bezpieczeństwo](SECURITY.md#po-polsku)
