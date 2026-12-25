"""Build dist/<id>-<version>.aopx for every folder under themes/. The output is the same bytes on every PC."""
import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "winter-love-dev/aoper-themes"
MEMBERS = ("manifest.json", "theme.json", "styles.json")


def archive(folder):
    # Stored, not deflated: compressed bytes differ between zlib versions.
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as bundle:
        for name in MEMBERS:
            member = zipfile.ZipInfo(name)
            member.create_system = 3
            bundle.writestr(member, (folder / name).read_bytes())
    return out.getvalue()


def pack(folder):
    meta = json.loads((folder / "release.json").read_text("utf-8"))
    key = meta["id"] + ".name"
    manifest = {
        "id": meta["id"], "kind": meta["kind"], "name": key, "author": REPO.split("/")[0], "repo": REPO,
        "version": meta["version"], "aop_min": meta["aop_min"], "aop_below": meta["aop_below"],
        "slots": [], "settings": [], "permissions": [],
    }
    files = {"i18n/en.ftl": key + " = " + meta["text"] + "\n", "screen.aoptheme.hex": archive(folder).hex()}
    body = json.dumps({"manifest": manifest, "files": files}, indent=1, sort_keys=True) + "\n"
    path = ROOT / "dist" / f"{meta['id']}-{meta['version']}.aopx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(body.encode())
    print(hashlib.sha256(body.encode()).hexdigest(), len(body), path.relative_to(ROOT))


for release in sorted((ROOT / "themes").glob("*/release.json")):
    pack(release.parent)
