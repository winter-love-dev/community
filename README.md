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
