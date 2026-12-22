# Private work in a public repository

[Project Server](../README.md) · [Polski](rozwoj.md)

Keep client projects, footage and database copies outside the repository. Use the ignored `local/` directory for scratch notes. Changes to tracked files can reach GitHub. Use synthetic data even for temporary examples.

## Protect a checkout

Install [Gitleaks 8](https://github.com/gitleaks/gitleaks/releases). Run once from the repository root after cloning.

```sh
python scripts/privacy.py --install
```

If Gitleaks is outside PATH, add `--scanner "path to executable"`. The installer saves local copies of the checks under `.git/hooks`. It never replaces existing hooks. Install separately for each clone.

Optionally put your private names and addresses in `.git/dpm-private-terms`, one per line in UTF-8. The list stays in this checkout. Current hooks match these substrings regardless of case. Keep passwords out of this file. Older copies of the scripts in `.git/hooks` need a separate update.

- **Before commit**, Git checks the public file list and scans staged changes.
- **Before push**, Git also checks intermediate commits. Deleting a secret in a later commit leaves it in the history.
- List intentional new public files by exact path in [public-files.txt](../scripts/public-files.txt). For new image inputs update the appropriate `.dockerignore` as well.

Scanners cannot recognize all private information. Stage files individually, review the actual changes and use a [GitHub noreply address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address). Keep raw logs and expanded `docker compose config` output private. If a secret was published, revoke and replace it immediately.

## Before publishing

In a Python 3.12 virtual environment run `python -m pip install -r panel/requirements.txt`. Check locally.

```sh
python scripts/compose.py --check
python -m unittest discover -s tests -v
git status --short
git diff --cached --stat
git diff --cached
```

Edit templates in `deployment/` and run `python scripts/compose.py` to regenerate the stacks. The web interface and database access live in `panel/app/`. SQL stays in `panel/sql/` for installer compatibility.

## Refresh desktop templates

Run `python scripts/desktop.py` in a clean reviewed checkout. Compare `dist/ServerTemplates.json` with `engine/ServerTemplates.json` in the Manager 0.10.0 source package. Copy only a reviewed catalog. Use the build, LAB wizard tests and database drill in its README. Older Manager 0.9.7 sources use `dotnet run --project tests/Configurator.csproj -c Release`. Generated host ZIP archives and environment files are private.

## Prepare a release

Run **Build PostgreSQL runtime** on `main` first with the new version, e.g. `0.6.0`. It builds PostgreSQL 16–18 for AMD64 and ARM64 from `runtime/postgres.tsv`. The build verifies the XML backport and tests each image before assembling its public tag. Update the version in the Compose and replication templates, regenerate both catalogs and run the tests.

Set the Unraid image version in `templates/davinci-project-manager.xml`. On GitHub Actions choose **Check or publish a release** from `main`. Enter an existing tag such as `v0.6.0` or `v0.6.0-rc.3`. Leave confirmation blank for a dry run.

The publishing job creates a draft. RC tags also set the pre-release flag. Verify the assets, add the Manager packages and update the checksums before publishing. The web panel and deployment images share a public GHCR package. The deployment tag ends in `-deployment` and the release Compose file pins its digest.

After reviewing results, enter `PUBLISH v0.6.0` using the exact tag. The workflow verifies commit ancestry, tests deployment and recovery, scans sources and images and pushes versioned images to GHCR. The first release may require setting package visibility to public before retrying. Release assets include Compose files, notices, license reports and a CycloneDX inventory for each published image, plus `SHA256SUMS`. Review the scan results and source distribution obligations before publishing.

The generator reads templates from the specified commit. For a local preview in a clean checkout run `python scripts/compose.py --release FULL_SHA --image-digest sha256:IMAGE_DIGEST`. The `dist/` directory must be empty. Never publish a working directory.
