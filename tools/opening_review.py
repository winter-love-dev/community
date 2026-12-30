"""EXT-OPENING-01 O7/O8. Compare the host's guide to the checked package. Never publish a second guide."""
import json

ABSENT = ("not_installed", "off", "failed", "older", "newer", "not_there")


def require(ok, field):
    if not ok:
        raise ValueError(f"opening.json: guide differs from package at {field}")


def words(files, language):
    # tab_kind::word uses the first definition and then falls back to English.
    result = {}
    for line in files.get(f"i18n/{language}.ftl", "").split("\n"):
        key, sep, value = line.partition("=")
        if sep:
            result.setdefault(key.strip(), value.strip())
    return result


def same(actual, expected, field):
    # JSON booleans and numbers must remain distinct.
    require(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True), field)


def compare(row, source, text, path):
    for key in ("name", "state", "form", "versions"):
        same(row[key], source[key], f"{path}.{key}")
    for key, default in (("permissions", []), ("example", "")):
        same(row[key], source.get(key, default), f"{path}.{key}")
    for key in ("title", "about", "gives", "takes", "size"):
        same(row[key], text(source.get(key + "_key", "")), f"{path}.{key}")
    for key, fields in (("calls", {"name": None, "way": None, "refusals": [], "time": "", "rate": ""}),
                        ("refusals", {"reason": None, "retry": None})):
        expected = []
        for item in source.get(key, []):
            values = {k: item.get(k, default) for k, default in fields.items()}
            expected.append(dict(values, about=text(item.get("about_key", ""))))
        same(row[key], expected, f"{path}.{key}")
    absent = source.get("absent", {})
    same(row["absent"], [dict(name=k, about=text(absent[k])) for k in ABSENT if k in absent], path + ".absent")
    same(row["changes"], [dict(name=item["version"], about=text(item.get("about_key", "")))
                          for item in source.get("changes", [])], path + ".changes")


def check(files, panel, guide):
    try:
        data = json.loads(files["opening.json"]) if "opening.json" in files else {"version": 1, "points": []}
        require(type(data["version"]) is int and data["version"] == 1, "version")
        points = data["points"]
        require(isinstance(points, list) and len(points) <= 16, "points")
        attached = [p["name"] for p in points if p["state"] in ("open", "closing")]
        names = panel.get("points", [])
        require(isinstance(names, list) and sorted(names) == sorted(attached), "panel.json.points")
        same(guide.get("addon"), panel.get("addon"), "panel.json.addon")
        english = words(files, "en")
        for language in ("en", "ko"):
            local = english if language == "en" else words(files, language)
            require(len(guide[language]) == len(points), language)
            for i, source in enumerate(points):
                compare(guide[language][i], source, lambda key: local.get(key) or english.get(key, ""),
                        f"{language}[{i}]")
    except (TypeError, KeyError, AttributeError, json.JSONDecodeError) as error:
        raise ValueError("opening.json: malformed package or incomplete guide") from error
