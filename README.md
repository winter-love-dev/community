# Aoper Community

Aoper reads [list.json](list.json) when you open Community. Use the app to browse extensions, review permissions and install a compatible version.

## Official extensions

| Source | Contents | Build from the linked directory |
| --- | --- | --- |
| [Automation](official/automation/) | Operator, templates and source connectors | `python3 operator/build.py dist` |
| [Themes](official/themes/) | Santa theme and previews | `python3 tools/build.py` |

The source snapshots come from aoper-automation at `c564355` and aoper-themes at `a8d3b68`. Each includes its Apache 2.0 license.

[Archived releases](official/archive/) preserve the original downloads by product and tag, including signatures and legacy themes. The Jira 1.0.0 package is in the archive. Its original release tag lacks a build definition for Jira. The automation snapshot builds triage 1.0.1.

Published packages retain their original repository identities and download URLs. Changing a repository identity requires rebuilding, signing and checking the release before the catalog can switch. Private runners remain access-controlled.

## Catalog checks

The [catalog bot](tools/bot.py) checks releases and maintains the list. Run these checks from the repository root.

```sh
python3 -m unittest discover tests
python3 tools/bot.py validate --out .
```
