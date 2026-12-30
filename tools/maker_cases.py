"""Read-only #269 §5-3 declaration trials. Never attest to a package, signer or host run."""
import json
import re
import sys

import awc_review
import declarations
import listing
import pictures
import release_format
import shortcut_requests


def check(condition):
    if not condition:
        raise ValueError("invalid declaration")


def text(value):
    check(isinstance(value, str) and value.strip() and value.isprintable())
    return value


def group(values):
    check(isinstance(values, list) and values)
    names = {text(value) for value in values}
    check(len(names) == len(values))
    return names


def number(value, lower=1, upper=None):
    check(type(value) is int and value >= lower and (upper is None or value <= upper))
    return value


def translations(messages):
    check(isinstance(messages, dict) and "en" in messages)
    for language, line in messages.items():
        text(language)
        text(line)


def runs(results, required):
    check(isinstance(results, dict) and results.keys() == required)
    check(all(result == "pass" for result in results.values()))


def platform_names(row):
    platforms = group(row["platforms"])
    check(platforms <= awc_review.SYSTEMS.keys())
    return platforms


def command_release(commands):
    # This pair projects a same-major update. Only command names and effects vary.
    check(isinstance(commands, dict) and commands)
    rows = [dict(name=text(k), effect=text(v)) for k, v in commands.items()]
    return dict(version="1.0.0", names=sorted("command:" + k for k in commands),
                about=dict(commands=dict(rows=rows)))


# Each question concerns a small projection, never the whole release. A text-only
# question ends after the required fields have been checked.
TEXT = {
    1: "id kind", 4: "intro changes", 9: "name", 10: "key", 11: "what_key",
    13: "after_key export", 14: "what_key why_key", 16: "conflict missing",
    17: "dark light", 19: "label non_colour", 22: "label non_colour",
    25: "when steps failed never", 26: "name", 27: "result example", 30: "closed",
    33: "name what_key gone_key", 36: "input output errors example",
    37: "parent", 38: "missing disabled", 41: "description", 42: "kind",
}
GROUPS = {16: "members", 22: "reading_order", 27: "args errors"}
RUNS = {18: "narrow full empty error loading", 21: "reader large_text contrast",
        40: "install off remove other_project"}


def inspect(item, row):
    check(isinstance(row, dict))
    for field in TEXT.get(item, "").split():
        text(row[field])
    if item in {13, 36, 38}:
        return
    if item in GROUPS:
        for field in GROUPS[item].split():
            group(row[field])
    elif item in RUNS:
        runs(row, set(RUNS[item].split()))
    elif item == 1:
        awc_review.release_number(row)
        awc_review.release_number(dict(version=row["aop_min"]))
    elif item == 2:
        check(re.fullmatch("[0-9a-f]{64}", row["built"]) and row["published"] == row["built"])
        runs(row["checks"], {"signature", "malware", "vulnerabilities"})
    elif item == 3:
        check(row["licence"] in release_format.LICENCES and row["licence"] in group(row["accepted"]))
    elif item == 4:
        pictures.check_rows(row["pictures"])
        group(row["pictures"])
    elif item == 5:
        translations(row["message"])
        check(group(row["languages"]) == row["message"].keys())
    elif item == 6:
        platform_names(row)
        check(group(row["screens"]) <= {"desktop", "terminal", "mobile"})
    elif item == 7:
        check(row["listing"] in listing.STATES)
    elif item == 8:
        check(group(row["permissions"]) <= group(row["consented"]))
    elif item == 9:
        check(type(row["min"]) is int and type(row["max"]) is int)
        number(row["default"], row["min"], row["max"])
    elif item == 10:
        check(not any(word in row["key"].casefold() for word in ("password", "token", "secret")))
    elif item == 11:
        check(row["place"] in {"project", "pc"} and type(row["leaves"]) is bool)
    elif item == 12:
        if number(row["data"]) > 1:
            text(row["older_key"])
    elif item == 14:
        check(declarations.host_name(row["name"]))
    elif item == 15:
        for field in ("memory", "storage", "ms"):
            number(row[field], upper=number(row["limits"][field]))
    elif item == 17:
        check((row["typography"], row["spacing"]) == ("host", "host"))
    elif item == 19:
        check(row["keyboard"] == "pass")
    elif item == 20:
        platform_names(row)
        # Bind the projected stroke to one declared command for the bot's B15 check.
        request = dict(name="sample", platform=row["platform"], keys=row["keys"])
        declarations.check_shortcuts(dict(commands=dict(rows=[dict(name="sample")]),
                                          shortcuts=dict(rows=[request])), row["platforms"])
    elif item == 23:
        translations(row["alt"])
        for line in row["alt"].values():
            pictures.check_alt(line)
    elif item == 24:
        runs(row["runs"], platform_names(row))
    elif item == 25:
        check(sum(len(row[field].encode("utf-8")) for field in TEXT[item].split()) <= 3000)
    elif item == 26:
        check(row["name"] in group(row["intents"]) and row["effect"] == "read")
    elif item == 28:
        if row["effect"] == "final":
            check(row["human"] is True)
        else:
            check(row["effect"] in {"read", "change"})
    elif item == 29:
        number(row["result_bytes"], upper=1 << 20)
    elif item == 30:
        check(row["install"] is False)
    elif item == 31:
        actions = row["commands"]
        check(isinstance(actions, dict) and actions[text(row["first"])] == "read")
        check(isinstance(row["acts"], list))
        for action in row["acts"]:
            check(actions[text(action)] in {"read", "change"})
    elif item == 32:
        runs(row["runs"], group(row["runners"]))
    elif item == 33:
        check(row["state"] == "planned")
    elif item == 34:
        check(row["trusted"] is False and row["role"] == "data")
    elif item == 35:
        check(row.keys() == {"closed"} and shortcut_requests.line(row["closed"]))
    elif item == 37:
        number(row["installed"], number(row["min"]), number(row["below"]) - 1)
    elif item == 39:
        declarations.check_names(command_release(row["previous"]), command_release(row["current"]))
    elif item == 41:
        check(group(row["buttons"]) <= group(row["tests"]))
    elif item == 42:
        check(isinstance(row["guides"], dict))
        text(row["guides"][row["kind"]])
    elif item == 43:
        translations(row["guide"])
    else:
        raise RuntimeError("missing maker check")


def decision(item, row):
    check(type(item) is int and 1 <= item <= 43)
    try:
        inspect(item, row)
    except (TypeError, KeyError, ValueError):
        return f"maker_{item:02d}"
    return "pass"


def results(cases):
    check(isinstance(cases, list) and len(cases) == 43)
    answers = []
    for item, case in enumerate(cases, 1):
        check(isinstance(case, dict) and case.keys() == {"number", "accept", "reject"})
        check(type(case["number"]) is int and case["number"] == item)
        good, bad = case["accept"], case["reject"]
        check(isinstance(good, dict) and isinstance(bad, dict) and good.keys() == bad.keys())
        check(sum(good[key] != bad[key] for key in good) == 1)
        pair = [decision(item, good), decision(item, bad)]
        if pair != ["pass", f"maker_{item:02d}"]:
            raise ValueError(f"unexpected declaration decisions for item {item}")
        answers.append(pair)
    return answers


def main():
    try:
        answers = results(json.load(sys.stdin, object_pairs_hook=awc_review.unique))
    except (ValueError, RecursionError):
        print("Expected 43 ordered declaration pairs, each with one failing mutation.", file=sys.stderr)
        return 2
    print(json.dumps(answers))
    return 0


if __name__ == "__main__":
    sys.exit(main())
