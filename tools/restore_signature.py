"""Export a reviewed catalog signature for the exact release file after a publisher key renewal."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import trust
import release_format


def restore(keys, entries, tag, package, out):
    matches = [(entry, row) for entry in entries for row in entry["releases"]
               if tag in ("v" + row["version"], entry["id"] + "-v" + row["version"])
               and row["url"] == f"https://github.com/{entry['repo']}/releases/download/{tag}/{package.name}"]
    if len(matches) != 1:
        raise ValueError("expected one listed release matching this tag and filename")
    entry, row = matches[0]
    trust.verify(keys, entry, row)
    if package.is_symlink() or not package.is_file() or package.stat().st_size != row["size"]:
        raise ValueError("expected the original regular release file")
    data = package.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != row["sha256"] or len(data) != row["size"]:
        raise ValueError("release file differs from the catalog")
    actual = release_format.signed_file(json.loads(data), digest, len(data))
    manifest = actual
    if (manifest["author"] != entry["author"]
            or trust.release_input(manifest, actual) != trust.release_input(entry, row)):
        raise ValueError("signed fields differ from the release manifest")
    candidate = out / (package.name + ".sig")
    with candidate.open("xb") as target:
        target.write(row["signature"].encode())
    return candidate


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tag")
    cli.add_argument("package", type=Path)
    cli.add_argument("--out", type=Path, required=True, help="existing directory for review")
    args = cli.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        pins = json.loads((root / "publishers.json").read_bytes())
        catalog = json.loads((root / "list.json").read_bytes())
        print(restore(pins["author_keys"], catalog["entries"], args.tag, args.package, args.out))
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as error:
        cli.error(str(error))


if __name__ == "__main__":
    main()
