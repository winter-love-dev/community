"""Build reproducible local releases using clang and the Rust toolchain's wasm linker."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
OWNER = "winter-love-dev"
REPO = OWNER + "/aoper-extensions"
RELEASES = json.loads((HERE.parent / "aop-extension.json").read_text())


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def wasm():
    host = next(line.split()[1] for line in subprocess.check_output(
        ["rustc", "-vV"], text=True).splitlines() if line.startswith("host:"))
    root = pathlib.Path(subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip())
    linker = root / "lib" / "rustlib" / host / "bin" / ("rust-lld.exe" if os.name == "nt" else "rust-lld")
    with tempfile.TemporaryDirectory() as tmp:
        obj = pathlib.Path(tmp) / "engine.o"
        mod = pathlib.Path(tmp) / "engine.wasm"
        subprocess.run(["clang", "--target=wasm32", "-ffreestanding", "-Oz", "-c",
                        str(HERE / "engine.c"), "-o", str(obj)], check=True)
        subprocess.run([str(linker), "-flavor", "wasm", "--no-entry", "--strip-all",
                        "--initial-memory=131072", "--max-memory=131072",
                        "--export=api", "--export=decide", "--export=include",
                        str(obj), "-o", str(mod)], check=True)
        return mod.read_bytes()


def build(dest):
    dest.mkdir(parents=True, exist_ok=True)
    index = []
    def package(key, kind, en, ko, files, slots=(), permissions=()):
        release = next(r for r in RELEASES if r["id"] == key)
        version = release["version"]
        if release["kind"] != kind or release["output"] != f"dist/{key}-{version}.aopx":
            raise ValueError("inconsistent release metadata")
        manifest = dict(id=key, kind=kind, name=key+".name", version=version,
                        author=OWNER, repo=release.get("repo", REPO),
                        aop_min=release.get("aop_min", "0.0.0"), aop_below="0.1.0",
                        slots=list(slots), permissions=list(permissions), settings=[],
                        platforms=["macos"] if key in ("source-slack","source-linear","source-google","source-slack-history") else ["macos", "linux", "windows"])
        for locale, name in (("en", en), ("ko", ko)):
            files["i18n/"+locale+".ftl"] = key+".name = "+name+"\n"
        data = encode(dict(manifest=manifest, files=files)).encode()
        output = dest / (key+"-"+version+".aopx")
        output.write_bytes(data)
        index.append(dict(id=key, kind=kind, version=version, file=output.name,
                          size=len(data), sha256=hashlib.sha256(data).hexdigest()))
    package("operator", "automation_runtime", "Operator", "오퍼레이터", {
        "module.hex": wasm().hex(),
        "runtime.json": encode(dict(api=1, module="module.hex", command="operator",
            panel="operators", subscriptions=["issue", "check", "inbox"])),
        "panel.json": encode(dict(kind="operators", fields=["name", "purpose", "state", "next"]))
    }, ["operator.command", "operator.panel"], ["project_read", "private_state"])
    package("source-github", "source_connector", "GitHub issues", "GitHub 이슈", {
        "connection.json": encode(dict(api=1, read="issue", transport="cli", mode="manual"))
    }, permissions=["issues_read"])
    package("source-slack", "source_connector", "Slack events", "Slack 이벤트", {
        "connection.json": encode(dict(api=1, read="message_metadata", transport="socket", mode="listen"))
    }, permissions=["socket_read"])
    for key,read,en,ko in [
        ('source-github-activity','pulls_checks','Pull requests and checks','GitHub 변경 요청과 검사'),
        ('source-linear','linear_issues','Linear issues','Linear 이슈'),
        ('source-google','mail_calendar','Google mail and calendars','Google 메일과 캘린더'),
        ('source-slack-history','channel_history','Slack history','Slack 대화 이력'),
    ]:
        package(key, "source_connector", en, ko, {
            "connection.json": encode(dict(api=1, read=read, transport="account",mode="manual"))
        },permissions=[read+"_read"])
    for entry in json.loads((HERE / "templates.json").read_text()):
        package(entry["id"], "operator_template", entry["en"], entry["ko"],
                {"template.json": encode(entry["template"])})
    if sorted(r["id"] for r in index) != sorted(r["id"] for r in RELEASES):
        raise ValueError("unbuilt release")
    (dest/"index.json").write_text(encode(index)+"\n")
    for row in index:
        print(row["sha256"], row["file"])


if __name__ == "__main__":
    build(pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "dist")
