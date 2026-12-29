"""EXT-ABOUT-01 B14. Bind a press to the alert in the checked file, including older releases."""
import json
import re


def line(value, limit=200):
    return (isinstance(value, str) and value.strip() and len(value) <= limit
            and not re.search(r"[\x00-\x1f\x7f-\x9f]", value))


def actions(about):
    if not isinstance(about, dict):
        raise ValueError("bad_about")
    if "alerts" not in about:
        return {}
    part = about["alerts"]
    if not isinstance(part, dict):
        raise ValueError("bad_alerts")
    if set(part) == {"closed"} and line(part["closed"]):
        return {}
    rows = part.get("rows")
    if set(part) != {"rows"} or not isinstance(rows, list) or not 1 <= len(rows) <= 32:
        raise ValueError("bad_alerts")
    places = about.get("places", {})
    destinations = places.get("rows", []) if isinstance(places, dict) else None
    if not isinstance(destinations, list) or any(not isinstance(p, dict) for p in destinations):
        raise ValueError("bad_alert_place")
    required = {"name", "when_key", "reach", "press", "ends"}
    result = {}
    for item in rows:
        if (not isinstance(item, dict) or not required <= item.keys() <= required | {"why_key", "place"}
                or not line(item["name"], 32) or item["name"] in result
                or not line(item["when_key"]) or "why_key" in item and not line(item["why_key"])
                or item["reach"] not in ("list", "popup") or item["press"] not in ("none", "go", "peek")
                or item["ends"] not in ("read", "time", "withdrawn")):
            raise ValueError("bad_alerts")
        press, place = item["press"], item.get("place")
        if (press == "go" and "place" not in item or press == "none" and "place" in item
                or "place" in item and (not line(place) or not any(p.get("name") == place for p in destinations))):
            raise ValueError("bad_alert_place")
        result[item["name"]] = press
    return result


def uses_post(files):
    """S22 limits the module to its declared points. Never infer a call from prose or raw Wasm."""
    if "panel.json" not in files:
        return False
    panel = json.loads(files["panel.json"])
    logic = panel.get("logic", {}) if isinstance(panel, dict) else None
    uses = logic.get("uses", []) if isinstance(logic, dict) else None
    if not isinstance(uses, list) or any(not isinstance(use, dict) for use in uses):
        raise ValueError("bad_alerts")
    return any(use.get("point") == "alert.post" for use in uses)


def check(row, kind, requested=None, *, required=False, files=None):
    about = row.get("about", {})
    declared = actions(about)
    if required and kind in ("panel", "tab") and "alerts" not in about:
        raise ValueError("missing_alerts")
    sends = kind == "panel" and files and (not required or not declared) and uses_post(files)
    if not declared and sends:
        raise ValueError("alerts_closed")
    # PT-ALERT-POST-01 measures the kind on the wire. Leave historical
    # rows readable for the compatibility comparison in preserve().
    if (required or sends) and any(len(name.encode("utf-8")) > 32 for name in declared):
        raise ValueError("bad_alert_name_bytes")
    if "alerts" in about and kind not in ("panel", "tab"):
        raise ValueError("bad_alerts")
    if {"alert:" + key for key in declared} != {n for n in row.get("names", []) if n.startswith("alert:")}:
        raise ValueError("invalid_public_names")
    for item in about.get("alerts", {}).get("rows", []):
        permissions = row.get("permissions", [])
        if item["reach"] != "popup":
            continue
        if ("why_key" not in item or not isinstance(permissions, list) or "notify_popup" not in permissions
                or requested is not None and (not isinstance(requested, list) or "notify_popup" not in requested)):
            raise ValueError("bad_alert_popup")


def preserve(old, new):
    # Unlike command compatibility, a retained alert can be pressed after a major upgrade.
    before, after = actions(old.get("about", {})), actions(new.get("about", {}))
    if before.keys() - after.keys():
        raise ValueError("public_name_removed")
    if any(after[name] != press for name, press in before.items()):
        raise ValueError("public_press_changed")
