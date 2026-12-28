"""EXT-ABOUT-01 B1, B3, B7. Publish only declarations from the checked bytes."""
import json
import re

import listing
import release_format

REQUIRED = {"panel", "tab", "source_connector", "design_bridge", "runner_adapter",
            "transport_adapter", "source_parser", "spec_import"}
PARTS = {"commands": "command", "auto": "auto", "places": "place"}


def names_of(row):
    names = row.get("names", [])
    if (not isinstance(names, list)
            or not all(isinstance(n, str) and re.fullmatch("(setting|point|command|auto|place):.+", n)
                       for n in names) or sorted(set(names)) != names):
        raise ValueError("invalid_public_names")
    return set(names)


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
    expected = {prefix + ":" + row["name"] for group, prefix in PARTS.items()
                for row in about.get(group, {}).get("rows", [])}
    actual = {name for name in names_of(report) if name.split(":")[0] in PARTS.values()}
    if expected != actual:
        raise ValueError("invalid_public_names")
    report["about"] = about


def major(row):
    return row["version"].split(".")[0]


def check_names(old, new):
    if major(old) != major(new):
        return
    if names_of(old) - names_of(new):
        raise ValueError("public_name_removed")
    def effects(row):
        return {c["name"]: c["effect"] for c in row.get("about", {}).get("commands", {}).get("rows", [])}
    past, now = effects(old), effects(new)
    if any(now.get(name) != effect for name, effect in past.items()):
        raise ValueError("public_effect_changed")


def check(package, report, entry):
    declaration(package, report)
    names_of(report)
    current = tuple(map(int, report["version"].split(".")))
    for old in listing.files(entry) if entry else []:
        other = tuple(map(int, old["version"].split(".")))
        if other <= current:
            check_names(old, report)
        elif "names" in old:
            check_names(report, old)
