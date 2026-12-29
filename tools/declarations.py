"""EXT-ABOUT-01 B1, B3, B7. Publish only declarations from the checked bytes."""
import json
import re

import alert_declarations
import listing
import release_format
import shortcut_requests

REQUIRED = {"panel", "tab", "source_connector", "design_bridge", "runner_adapter",
            "transport_adapter", "source_parser", "spec_import"}
PARTS = {"commands": "command", "auto": "auto", "places": "place"}


def names_of(row):
    names = row.get("names", [])
    if (not isinstance(names, list)
            or not all(isinstance(n, str) and re.fullmatch("(setting|point|command|auto|place|alert):.+", n)
                       for n in names) or sorted(set(names)) != names):
        raise ValueError("invalid_public_names")
    return set(names)


def host_name(host):
    if not isinstance(host, str) or len(host) > 253:
        return False
    parts = host.removeprefix("*.").split(".")
    return all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", part) for part in parts)


def translated(texts):
    return (isinstance(texts, dict) and 1 <= len(texts) <= 32
            and all(isinstance(language, str) and re.fullmatch(r"[a-z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", language)
                    and isinstance(text, str) and text.strip() and len(text.encode()) <= 256
                    and not re.search(r"[\x00-\x1f\x7f-\x9f]", text)
                    for language, text in texts.items()))


def check_sends(row):
    """EXT-CATALOG-01 C84, EXT-ABOUT-01 B12. Keep the checker's actual translations."""
    items = row.get("sends", [])
    if not isinstance(items, list) or len(items) > 32:
        raise ValueError("bad_sends")
    hosts = []
    for item in items:
        if (not isinstance(item, dict) or set(item) != {"host", "what", "why"}
                or not host_name(item["host"]) or item["host"] in hosts
                or not translated(item["what"]) or not translated(item["why"])
                or item["what"].keys() != item["why"].keys()):
            raise ValueError("bad_sends")
        hosts.append(item["host"])
    if release_format.version(row) == 2 or "about" in row:
        about = row.get("about", {})
        sends = about.get("sends", {}) if isinstance(about, dict) else None
        declared = sends.get("rows", []) if isinstance(sends, dict) else None
        if (not isinstance(declared, list) or not all(isinstance(item, dict) for item in declared)
                or hosts != [item.get("name") for item in declared]):
            raise ValueError("sends_mismatch")


def check_shortcuts(about, platforms):
    try:
        shortcut_requests.check(about, platforms)
    except ValueError as error:
        raise ValueError("bad_shortcuts") from error


def declaration(package, report):
    report.pop("about", None)
    if release_format.version(package) == 1:
        return
    if "names" not in report:
        raise ValueError("missing_public_names")
    source = package["files"].get("about.json")
    if source is None and package["manifest"]["kind"] not in REQUIRED:
        return
    if not isinstance(source, str) or len(source.encode()) > 256 * 1024:
        raise ValueError("bad_about")
    about = json.loads(source)
    if not isinstance(about, dict) or type(about.get("version")) is not int or about["version"] != 1:
        raise ValueError("bad_about")
    check_shortcuts(about, package["manifest"].get("platforms", []))
    expected = {prefix + ":" + row["name"] for group, prefix in PARTS.items()
                for row in about.get(group, {}).get("rows", [])}
    actual = {name for name in names_of(report) if name.split(":")[0] in PARTS.values()}
    if expected != actual:
        raise ValueError("invalid_public_names")
    report["about"] = about


def major(row):
    return row["version"].split(".")[0]


def check_names(old, new):
    alert_declarations.preserve(old, new)
    if major(old) != major(new):
        return
    if names_of(old) - names_of(new):
        raise ValueError("public_name_removed")

    def rows(release, part):
        result = {}
        for item in release.get("about", {}).get(part, {}).get("rows", []):
            if item["name"] in result:
                raise ValueError("invalid_public_names")
            result[item["name"]] = item
        return result

    for part, fields in (("commands", ("effect",)), ("auto", ("first", "acts", "waits")),
                         ("alerts", ("place", "reach", "ends"))):
        now = rows(new, part)
        for name, before in rows(old, part).items():
            after = now.get(name, {})
            if any(after.get(k) != before.get(k) for k in fields):
                raise ValueError("public_effect_changed" if part == "commands" else "public_meaning_changed")
            if before.get("state") == "open" and after.get("state") != "open":
                raise ValueError("public_meaning_changed")


def check(package, report, entry):
    declaration(package, report)
    if release_format.version(package) == 1 and "about.json" in package.get("files", {}):
        about = json.loads(package["files"]["about.json"])
        check_shortcuts(about, package.get("manifest", {}).get("platforms", []))
        check_sends(dict(report, about=about))
    else:
        check_sends(report)
    names_of(report)
    manifest = package.get("manifest", {})
    alert_declarations.check(report, manifest.get("kind"), manifest.get("permissions", []),
                             required=release_format.version(package) == 2, files=package.get("files"))
    current = tuple(map(int, report["version"].split(".")))
    for old in listing.files(entry) if entry else []:
        other = tuple(map(int, old["version"].split(".")))
        if other <= current:
            check_names(old, report)
        elif "names" in old:
            check_names(report, old)
