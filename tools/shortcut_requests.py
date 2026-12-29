"""EXT-ABOUT-01 B15. Shared by the maker and store. Never assigns a key."""
import re


def line(text):
    return (isinstance(text, str) and 0 < len(text) <= 200 and text.strip()
            and not re.search(r"[\x00-\x1f\x7f-\x9f]", text))


def stroke(keys, mac):
    if not isinstance(keys, str):
        return False
    function = r"F(?:[1-9]|1[0-2])"
    if re.fullmatch(function, keys):
        return True
    if not keys.startswith("App+"):
        return False
    key = keys[4:]
    if mac and key.startswith("Shift+"):
        key = key[6:]
        reserved = "345Z"
    else:
        reserved = "ACHMQSVXZ" if mac else "CVZ"
    return bool(re.fullmatch(r"[A-Z0-9]|" + function, key)) and key not in reserved


def check(about, platforms):
    def need(ok, path, fix):
        if not ok:
            raise ValueError(f"about.json.shortcuts{path}: {fix}")

    need(isinstance(about, dict), "", "use a JSON object for about.json")
    if "shortcuts" not in about:
        return None
    part = about["shortcuts"]
    need(isinstance(part, dict), "", "close this part or declare rows")
    if set(part) == {"closed"}:
        need(line(part["closed"]), ".closed", "explain in one line of up to 200 characters")
        return part
    rows = part.get("rows")
    need(set(part) == {"rows"} and isinstance(rows, list) and 1 <= len(rows) <= 32,
         ".rows", "supply 1 to 32 requests or a closed reason")
    commands = about.get("commands")
    declared = commands.get("rows") if isinstance(commands, dict) else None
    need(isinstance(declared, list) and 1 <= len(declared) <= 32
         and all(isinstance(c, dict) and line(c.get("name")) for c in declared)
         and len({c["name"] for c in declared}) == len(declared),
         "", "supply distinct command names in commands.rows")
    seen = set()
    for i, row in enumerate(rows):
        at = f".rows[{i}]"
        need(isinstance(row, dict) and set(row) == {"name", "platform", "keys"},
             at, "supply only name, platform and keys")
        name, system = row["name"], row["platform"]
        need(any(c["name"] == name for c in declared), at + ".name", "name one of this package's commands")
        need(system in ("linux", "macos", "windows") and (not platforms or system in platforms),
             at + ".platform", "choose a desktop system supported by the package")
        need((name, system) not in seen, at, "request only one key per command and platform")
        seen.add((name, system))
        need(stroke(row["keys"], system == "macos"), at + ".keys",
             "request one unreserved stroke such as App+K or F8")
    return part
