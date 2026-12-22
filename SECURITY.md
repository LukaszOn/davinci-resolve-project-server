# Security and privacy

[Report a vulnerability privately](https://github.com/LukaszOn/davinci-resolve-project-server/security/advisories/new). Include the version, deployment variant, impact and steps using synthetic data. Report only on systems you own or may test.

Do not post credentials, raw logs, connection strings, screenshots with identifying details, project files or archives. If a credential was published, revoke it immediately. Deleting a commit alone cannot invalidate it.

Use the current stable release on a private network. Keep the administration interfaces local or behind a VPN and HTTPS. Protect the host, `.env`, secret volumes and backup storage. Only restore trusted archives.

## PostgreSQL runtime in 0.6.0

The [runtime build](runtime/Dockerfile) recompiles gosu and go-cron with Go 1.27.5 to address [CVE-2025-68121](https://pkg.go.dev/vuln/GO-2026-4337). It applies the [Ubuntu backport](https://ubuntu.com/security/CVE-2026-6653) of the upstream XML fix to Debian's libxml2 source before building the package.

Debian version matching alone may still flag [CVE-2026-6653](https://security-tracker.debian.org/tracker/CVE-2026-6653). The [OpenVEX statement](runtime/libxml2.openvex.json) applies only to the exact `+dpm1` build. [The runtime test](runtime/verify.sh) checks the installed library, runs both raw and VEX-aware scans and exercises PostgreSQL XML parsing. Use the statement only with the corresponding Project Server images.

## Po polsku

[Zgłoś problem prywatnie](https://github.com/LukaszOn/davinci-resolve-project-server/security/advisories/new). Podaj wersję, wariant instalacji, skutki i kroki na fikcyjnych danych. Do publicznych zgłoszeń nie dodawaj haseł, surowych logów, plików projektów ani kopii baz. Ujawnione hasło lub token od razu unieważnij.

Używaj stabilnego wydania w prywatnej sieci. Chroń host, `.env`, woluminy sekretów i kopie. Przywracaj wyłącznie archiwa z zaufanego źródła.

W obrazach 0.6.0 narzędzia gosu i go-cron skompilowano z Go 1.27.5. Pakiet libxml2 zawiera poprawkę CVE-2026-6653 przeniesioną do źródeł Debiana. Skan oparty na numeracji Debiana może nadal wskazywać ten wpis. [Dokument OpenVEX](runtime/libxml2.openvex.json) dotyczy wyłącznie przebudowanego pakietu z końcówką `+dpm1` w obrazach tego wydania. W logach budowania są oba wyniki skanowania.
