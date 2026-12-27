# Aoper Community

Aoper reads [list.json](list.json) when you open Community. Use the app to browse extensions, review permissions and install a compatible version.

## Official extensions

| Source | Contents | Build from the linked directory |
| --- | --- | --- |
| [Extensions](official/extensions/) | Claude and Codex runners, AWC preset and Rust recipes | `python3 tools/pack.py` |
| [Automation](official/automation/) | Operator, templates and source connectors | `python3 operator/build.py dist` |
| [Themes](official/themes/) | Santa theme and previews | `python3 tools/build.py` |

Automation and Themes each include its Apache 2.0 license.

Listed releases are published and signed under this repository.

## Release screenshots

List optional screenshots in the release metadata in display order. Attach each file to the same release as the package. Keep personal media out of the package and remove private information and metadata from screenshots before uploading them.

```json\n{"images": [{"file": "panel.png", "alt": "A compact review log with two entries"}]}\n```

Use at most six static PNG or JPEG files. Each file must be at most 2 MiB and each side at most 4096 pixels. Use one line of plain text for each description, up to 200 characters. The scanner verifies the actual files and derives sizes, dimensions and hashes. A failed update keeps the last passing release. Omit images or set the list to [] on a new version to publish without screenshots.

## Catalog checks

The [catalog bot](tools/bot.py) checks releases and maintains the list. Run these checks from the repository root.

```sh
python3 -m pip install -r tools/requirements.txt
python3 -m unittest discover tests
python3 tools/bot.py validate --out .
```

## Scan configuration

Set `AOP_REPO` to the repository that supplies the released Linux checker. Its latest stable release must have a version tag, one `aop-linux-x86_64.tar.gz` with a release SHA-256 digest, and one regular `aop` file at the archive root. Scheduled scans are skipped while `AOP_REPO` is unset. A manual scan without it, or any scan whose checker is missing, reports a failure. Neither case publishes a new list.

A manual scan defaults to a dry run. Inspect the output artifact before enabling publication. Scheduled scans retain their normal publishing path. Only paths in the trusted `catalog_sources` configuration can add official build roots. Community packages keep `aop-extension.json` at the repository root.

[Catalog scan health](.github/workflows/scan-health.yml) independently checks the last 30 scheduled runs once a day. The run summary warns after three consecutive skips, after 36 hours without a completed scheduled run, or when the most recent scan failed. Manual trials do not reset the count. The check needs read access only and never runs the publisher. Run it locally with `python3 tools/scan_health.py winter-love-dev/community`.
