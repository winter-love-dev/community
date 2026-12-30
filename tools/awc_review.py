"""Compare a signed scan with a reviewer's locally generated AWC plan and host observations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

import trust
import release_format

STAGES = ("manifest", "kind_rules", "hash", "rebuild", "malware", "vulnerabilities", "sandbox")
BASE = {"strict_catalog": "ok", "install": "ok", "open": "ok", "refresh": "ok",
        "reject_invalid_args": "bad_args", "deny_unapproved": "denied", "close": "ok",
        "reject_stale": "unknown_instance", "disable": "not_enabled", "remove": "not_enabled"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(items):
    obj = dict(items)
    require(len(items) == len(obj), "duplicate field")
    return obj


def read(path):
    with path.open("rb") as source:
        return json.load(source, object_pairs_hook=unique)


def scan_report(text, exit_code):
    """Never treat a malformed or unsuccessful checker response as a completed scan."""
    result = json.loads(text, object_pairs_hook=unique)
    require(isinstance(result, dict) and type(result.get("ok")) is bool, "invalid scan result")
    if result["ok"]:
        require(exit_code == 0 and type(result.get("complete")) is bool, "invalid scan status")
    return result


def full_scan(report):
    stages = report.get("stages")
    return (report.get("ok") is True and report.get("complete") is True
            and isinstance(stages, list) and len(stages) == len(STAGES)
            and all(isinstance(row, dict) and row.get("stage") == name and row.get("result") == "pass"
                    for name, row in zip(STAGES, stages)))


# Only published reason codes may reach state.json and last_failed. Scanner diagnostics,
# even when they look like an identifier, are private to the run.
PUBLIC_STAGES = frozenset((*STAGES, "aop", "pack", "images", "release"))
RELEASE_ERRORS = frozenset("""
    retention_failed identity_mismatch signature_missing bad_signature invalid_source bad_format connection_trials
    manifest_mismatch bad_about invalid_public_names bad_sends sends_mismatch bad_shortcuts
    missing_alerts alerts_closed bad_alerts bad_alert_popup bad_alert_place public_press_changed
    missing_public_names public_name_removed public_effect_changed public_meaning_changed
    missing_closing_notice invalid_closing_notice closing_period
""".split())
PUBLIC_ERRORS = RELEASE_ERRORS | frozenset("""
    incomplete skip skipped check_failed aop_error asset_missing invalid_id id_taken id_like agent_refused
    hash_mismatch tag_mismatch kind_mismatch no_source_file bad_source_file id_not_in_source no_source_entry
    not_reproducible build_failed build_timeout no_sh no_python3 no_output copy_failed
    malware_found scanner_error vulnerable crash sandbox_crash pack_unknown_item
    image_unavailable image_release image_size image_metadata image_alt image_hash image_fields
    image_name image_decode image_width image_height image_dimensions images_count
    list_unavailable unknown_extension no_range newer_app no_fit ext_bad_signature ext_kind_mismatch kind_later
    preset_invalid forbidden literal_text not_agreed ext_not_installed collision bad_tab bad_preset bad_offer
    release_not_raised out_of_range no_file bad_file ext_too_large person_only community_off gh_missing
    not_signed_in react_consent removed not_offered own_copy save_failed download_failed
""".split())


def failure(report):
    """A skipped scanner may be followed by a passed sandbox. Publish no raw diagnostics."""
    stages = report.get("stages")
    fallback = dict(stage="release", result="incomplete")
    if not isinstance(stages, list):
        return fallback
    skipped = None
    for row in reversed(stages):
        if not isinstance(row, dict):
            return fallback
        stage, result = row.get("stage"), row.get("result")
        if result == "pass":
            continue
        if (not isinstance(stage, str) or stage not in PUBLIC_STAGES
                or not isinstance(result, str) or result not in PUBLIC_ERRORS):
            return fallback
        public = dict(stage=stage, result=result)
        if result not in ("skip", "skipped"):
            return public
        skipped = public
    return skipped or fallback


def snapshot(report):
    if report.get("signature"):
        digest = report.get("sha256")
        if full_scan(report) and isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest):
            return dict(ok=True, sha256=digest, stages=[dict(stage=name, result="pass") for name in STAGES])
    elif report.get("ok") is True and report.get("complete") is True:
        # Legacy releases only record the final sandbox result. Never copy arbitrary labels.
        rows = report.get("stages")
        if isinstance(rows, list) and rows and isinstance(rows[-1], dict):
            if rows[-1].get("stage") == "sandbox" and rows[-1].get("result") == "pass":
                return dict(ok=True, stages=[dict(stage="sandbox", result="pass")])
    return dict(ok=False, stages=[failure(report)])


def plan_terms(item):
    """AWC describe gives the manifest fields. Only the package has the outer format number."""
    if "format" not in item and "api" in item and "aop_below" not in item:
        return release_format.terms(dict(item, format=2))
    return release_format.terms(item)


SYSTEMS = {"linux": "Linux", "macos": "Darwin", "windows": "Windows"}
PANEL_TRIALS = {"install", "off", "remove", "other_project", "narrow", "keyboard"}


def check_logic(panel, commands, permissions, trials):
    """W180. Account for every intent, including actions unavailable to an agent."""
    logic = panel.get("logic")
    intents = {} if logic is None else {row["name"]: row.get("args", {}) for row in logic["intents"]}
    require(logic is None or 1 <= len(intents) == len(logic["intents"]) <= 16, "package_mismatch")
    require(set(commands) <= intents.keys() and (not permissions or logic is not None), "package_mismatch")
    expected = {}
    samples = {"count": "0", "flag": "false", "text": "sample"}
    for name, args in intents.items():
        call = dict(instance="$opened", intent=name)
        expected["intent_ok_" + name] = (dict(call, args={k: samples[v] for k, v in args.items()}), "ok")
        expected["intent_bad_" + name] = (dict(call, args={} if args else {"extra": "1"}), "bad_args")
    for permission in permissions:
        expected["deny_" + permission] = (dict(permission=permission, consent=False, effect="none"), "denied")
    seen = {row["name"]: (row.get("input"), row["expected"]) for row in trials
            if row["name"].startswith(("intent_ok_", "intent_bad_")) or
            (row["name"].startswith("deny_") and "permission" in row.get("input", {}))}
    # JSON types matter for the consent flag (zero must not stand in for false).
    require(json.dumps(expected, sort_keys=True) == json.dumps(seen, sort_keys=True), "package_mismatch")


def panel_scopes(package, plan, release, platforms):
    """Reconstruct the submitted scope from the actual bytes. Do not execute package code."""
    def check(ok):
        require(ok, "package_mismatch")

    def text(value):
        return isinstance(value, str) and value.strip() and value.isprintable()

    def rows(part):
        group = about[part]
        check(isinstance(group, dict))
        if part != "trials" and set(group) == {"closed"}:
            check(text(group["closed"]))
            return []
        check(set(group) == {"rows"} and isinstance(group["rows"], list) and 1 <= len(group["rows"]) <= 32)
        seen = set()
        for row in group["rows"]:
            check(isinstance(row, dict) and text(row["name"]))
            key = (row["name"], row["platform"]) if part == "trials" else row["name"]
            check(key not in seen)
            seen.add(key)
        return group["rows"]

    try:
        item = plan["listing"]
        path = Path(package)
        check(path.is_file() and path.stat().st_size == release["size"])
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        check(digest == release["sha256"] and len(raw) == release["size"])
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        check(set(body) == {"manifest", "files", "format"})
        manifest = release_format.signed_file(body, digest, len(raw))
        release_format.confirm(manifest, dict(release, id=item["id"]))
        check(all(manifest[key] == item[key] for key in ("kind", "repo", "author")))
        check(manifest.get("platforms", []) == item.get("platforms", []))
        permissions = manifest["permissions"]
        check(isinstance(permissions, list) and all(map(text, permissions)) and len(set(permissions)) == len(permissions))
        source = body["files"]["about.json"]
        check(isinstance(source, str) and len(source.encode()) <= 256 * 1024)
        about = json.loads(source, object_pairs_hook=unique)
        check(type(about["version"]) is int and about["version"] == 1)
        # C20 records the checked declarations in the listing. Never use a second,
        # publisher-supplied copy of them to decide which observations are due.
        check(json.dumps(about, sort_keys=True, allow_nan=False) ==
              json.dumps(release["about"], sort_keys=True, allow_nan=False))
        commands = []
        for row in rows("commands"):
            check(row["state"] in ("open", "planned"))
            if row["state"] == "open":
                check(row["effect"] == "read")
                commands.append(row["name"])
        kept = sorted((row["name"], row["place"]) for row in rows("keeps"))
        check(all(place in ("project", "pc") for _, place in kept))
        panel = json.loads(body["files"]["panel.json"], object_pairs_hook=unique)
        check_logic(panel, commands, permissions, plan["trials"])
        stored = {key for key in ("page", "records") if panel.get(key) is not None}
        if "storage" in permissions:
            stored.add("saved")
        check(stored == {name for name, _ in kept})
        trials = {platform: set() for platform in platforms}
        for row in rows("trials"):
            check(row["platform"] in trials and row["result"] == "pass" and text(row["proof"]))
            trials[row["platform"]].add(row["name"])
        check(all(PANEL_TRIALS <= names for names in trials.values()))
        return {platform: dict(commands=sorted(commands), permissions=sorted(permissions),
                               keeps=[dict(name=name, place=place) for name, place in kept], trials=sorted(names))
                for platform, names in trials.items()}
    except (TypeError, KeyError, ValueError, AttributeError, OSError, RecursionError):
        # No private paths, malformed data or declaration text in review output.
        raise ValueError("package_mismatch") from None


def compare(keys, listing, state, plan, proof, host, tag, platform="linux", additional=(),
            *, reference=None, host_version=None, package=None):
    """Each observation needs an independently supplied host identity, one per platform."""
    rows = [(platform, host, proof), *additional]
    strict = reference is not None or host_version is not None or package is not None
    if strict:
        require(isinstance(host_version, str), "host_version_mismatch")
        require(isinstance(reference, dict) and set(reference) == {"en", "ko"}
                and all(isinstance(body, str) and body.strip() for body in reference.values())
                and reference == plan.get("reference"), "reference_mismatch")
        require("aop_below" not in plan["listing"] and plan_terms(plan["listing"]).get("format") == 2,
                "strict_format_required")
        digest_plan = sha256(json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    declared = plan["listing"].get("platforms")
    if declared is not None:
        require(isinstance(declared, list) and declared and all(p in SYSTEMS for p in declared)
                and len(set(declared)) == len(declared), "invalid platform list")
    # B6. With no manifest list a strict review still needs a host for every
    # system in about.json. panel_scopes checks this exact set against the bytes.
    expected = set(declared or ([p for p, _, _ in rows] if strict else [platform]))
    require(len(rows) == len(expected) and {p for p, _, _ in rows} == expected,
            "one observation per declared platform required")
    require(len({digest for _, digest, _ in rows}) == len(rows), "reused host across platforms")
    results = {}
    for system, digest, observed in rows:
        identity = observed["host"]
        if strict:
            require(identity.get("version") == host_version, "host_version_mismatch")
            require(observed.get("plan_sha256") == digest_plan, "plan_mismatch")
        require(system in SYSTEMS and identity.get("system") == SYSTEMS[system]
                and isinstance(identity.get("arch"), str) and identity["arch"].strip()
                and (system != "macos" or identity["arch"] in ("arm64", "x86_64")),
                "observation platform or architecture mismatch")
        results[system] = _compare_one(keys, listing, state, plan, observed, digest, tag, system, host_version)
    review = dict(results[platform], hosts={p: r["host"] for p, r in results.items()},
                  transitions_by_platform={p: r["transitions"] for p, r in results.items()})
    if strict:
        # Only read a local candidate after every signed scan, host and plan
        # check above. The independently obtained observations remain essential.
        item = plan["listing"]
        entry, = (e for e in listing["entries"] if e["id"] == item["id"])
        release, = (r for r in entry["releases"] if r["version"] == item["version"])
        scopes = panel_scopes(package, plan, release, expected)
        for system, _, observed in rows:
            require(observed.get("scope") == scopes[system], "scope_mismatch")
        review.update(host_version=host_version, plan_sha256=digest_plan)
    return review


def host_supports(terms, known):
    """EXT-FORMAT-01 F1 to F5 at the time of this strict review."""
    if "aop_below" in terms:
        return
    require(isinstance(known, dict)
            and all(type(known.get(k)) is int for k in ("format", "api_oldest", "api"))
            and known["format"] >= terms["format"]
            and 1 <= known["api_oldest"] <= terms["api"] <= known["api"]
            and all(isinstance(known.get(k), list) and all(isinstance(s, str) for s in known[k])
                    for k in ("needs", "licences"))
            and set(terms["needs"]) <= set(known["needs"])
            and terms["licence"] in known["licences"] and terms["policy"] == known.get("policy"),
            "host_format: rerun on a host serving this API, features, licence and policy")


TRANSITIONS = (("install_previous", "previous"), ("update", "candidate"), ("rollback", "previous"),
               ("restart", "previous"), ("update_again", "candidate"))


def release_number(row):
    value = row.get("version")
    require(isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", value),
            "invalid release number")
    return tuple(map(int, value.split(".")))


def host_range(row, version):
    """C7, C23. A legacy rollback may have an upper bound, and any release may be cut short."""
    host = release_number({"version": version})
    require(host >= release_number({"version": row["aop_min"]}), "host_version_too_old")
    for key in ("aop_below", "broken_from"):
        if row.get(key) is not None:
            require(host < release_number({"version": row[key]}), "host_version_out_of_range")


def transitions(keys, entry, candidate, plan, proof, system, host_version=None):
    """A single-release check cannot attest to a rollback. Review updates against the last signed release."""
    before = [row for row in entry["releases"] if release_number(row) < release_number(candidate)
              and (not row.get("platforms") or system in row["platforms"])]
    if not before:
        require("lifecycle" not in proof, "no earlier release for this platform")
        return 0
    previous = max(before, key=release_number)
    require(sum(r["version"] == previous["version"] for r in before) == 1
            and previous["sha256"] != candidate["sha256"], "need distinct releases for rollback")
    trust.verify(keys, entry, previous)
    if host_version is not None:
        host_range(previous, host_version)
    host_supports(release_format.terms(previous), proof.get("understood"))
    required = [dict(name=name, release=which, status="unrun") for name, which in TRANSITIONS]
    require(plan.get("profile", {}).get("lifecycle") == required, "regenerate the complete lifecycle plan")
    files = dict(previous=previous, candidate=candidate)
    observed = [dict(name=name, id=entry["id"], kind=entry["kind"], version=files[which]["version"],
                     sha256=files[which]["sha256"]) for name, which in TRANSITIONS]
    require(proof.get("lifecycle") == observed, "check installed releases after update, rollback and restart")
    return len(observed)


def _compare_one(keys, listing, state, plan, proof, host, tag, system, host_version):
    require(re.fullmatch("[a-f0-9]{64}", host) and proof["host"]["sha256"] == host, "host mismatch")
    require(plan["command"] == "aopw extension describe" and type(plan.get("exit")) is int and plan["exit"] == 0
            and plan["stage"] == "author_description" and plan["template"] == proof["template"] == "26.12.27"
            and type(plan["version"]) is int and type(proof["version"]) is int
            and plan["version"] == proof["version"] == 1, "unsupported plan")
    item = plan["listing"]
    ident, version, digest = item["id"], item["version"], item["sha256"]
    require(re.fullmatch("[a-f0-9]{64}", digest) and tag in ("v" + version, ident + "-v" + version),
            "invalid digest or tag")
    require(listing["author_keys"] == keys and item["kind"] == "panel", "unsupported catalog")
    require(not any(row["id"] == ident for row in listing["removed"]), "removed package")
    entry, = (e for e in listing["entries"] if e["id"] == ident)
    release, = (r for r in entry["releases"] if r["version"] == version)
    require(release.get("platforms", []) == item.get("platforms", []),
            "plan platform list differs from the scanned release")
    if host_version is not None:
        require(release_format.version(release) == 2 and "aop_below" not in release, "strict_format_required")
        host_range(release, host_version)
    terms = release_format.terms(release)
    trust.verify(keys, entry, release)
    host_supports(terms, proof.get("understood"))
    require(all(entry[k] == item[k] for k in ("author", "repo", "kind"))
            and plan_terms(item) == terms
            and all(release[k] == item[k] for k in ("sha256", "aop_min", "permissions")),
            "plan differs from signed release")
    scanned = state["checked"][entry["repo"]][tag]
    require(scanned.get("ok") is True and scanned.get("sha256") == digest
            and scanned["stages"] == [dict(stage=s, result="pass") for s in STAGES], "need a full signed scan")
    catalog = proof.get("catalog", {})
    require((proof["package"], proof["release"], proof["sha256"]) == (ident, version, digest)
            and type(catalog.get("size")) is int and catalog["size"] == release["size"]
            and all(catalog.get(k) == entry[k] for k in ("author", "repo"))
            and catalog.get("stages") == dict.fromkeys(STAGES, "pass"), "host catalog mismatch")
    trials = plan["trials"]
    expected = {row["name"]: row["expected"] for row in trials}
    require(BASE.items() <= expected.items() and len(trials) == len(expected)
            and all(row["status"] == "unrun" for row in trials), "incomplete or altered trial plan")
    require(proof["unrun"] == [] and proof["passed"] == expected, "different trial results")
    count = transitions(keys, entry, release, plan, proof, system, host_version)
    return dict(id=ident, version=version, sha256=digest, host=host, stages=len(STAGES),
                trials=len(trials), transitions=count)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("scan", type=Path, help="directory containing the scan's list.json and state.json")
    cli.add_argument("plan", type=Path)
    cli.add_argument("observed", type=Path)
    cli.add_argument("--tag", required=True)
    cli.add_argument("--host-sha256", required=True)
    cli.add_argument("--platform", choices=sorted(SYSTEMS), default="linux")
    cli.add_argument("--also", nargs=3, action="append", default=[], metavar=("PLATFORM", "HOST_SHA256", "OBSERVED"))
    cli.add_argument("--strict-reference", type=Path, help="candidate store API reference JSON (en, ko)")
    cli.add_argument("--host-version", help="independent host release pin for every tested platform")
    cli.add_argument("--package", type=Path, help="original format 2 panel .aopx reviewed on the trusted hosts")
    a = cli.parse_args()
    if len({value is None for value in (a.strict_reference, a.host_version, a.package)}) != 1:
        cli.error("--strict-reference, --host-version and --package must be supplied together")
    try:
        pins = read(Path(__file__).resolve().parents[1] / "publishers.json")
        result = compare(pins["author_keys"], read(a.scan / "list.json"), read(a.scan / "state.json"),
                         read(a.plan), read(a.observed), a.host_sha256, a.tag, a.platform,
                         [(name, digest, read(Path(path))) for name, digest, path in a.also],
                         reference=read(a.strict_reference) if a.strict_reference else None,
                         host_version=a.host_version, package=a.package)
    except ValueError as error:
        cli.error(f"Could not verify review evidence: {error}")
    except (TypeError, KeyError, AttributeError, OSError, RecursionError):
        cli.error("Could not match the signed scan, plan and observations. Check the tag, host and release.")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
