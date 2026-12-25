"""Run the first loop (FLOW-CLIENT-OPERATE-01 S1-S8, desktop unless SURFACE says else) in an aoper-wip sandbox with one real runner.

usage: python3 tools/real_run.py <aoper-wip root> <runner> [<runner> ...]
Before S5 (before the app starts with MAIN_FIRST=1, so the real Main takes the request; SAY is what the person types,
EXPECT the seconds each step may take, READY the seconds Main gets to start) it registers runners/<runner>/v*.md of the runners named (preview, agree as the person) and gives the
named runners the worker and lead roles, the fake runner none. MAIN=1 also makes the first runner Main; REVIEW=<runner>
turns on review of every change, a build and a test command, with that runner as reviewer. Logs: the sandbox's daemon.log and data/launch/.
"""
import glob, json, os, sys, time
root = os.path.abspath(sys.argv[1])
runners = sys.argv[2:] or ["claude"]
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
target = os.environ.get("CARGO_TARGET_DIR", os.path.join(root, "target"))
os.environ["PATH"] = os.path.join(target, "debug") + ":" + os.environ["PATH"]
os.environ["AOPW_FAKE_DIR"] = os.path.join(root, "awc/aopw/fake")
import importlib.util
spec = importlib.util.spec_from_file_location("q", os.path.join(root, "awc/aopw/dev/aopw_qa.py"))
q = importlib.util.module_from_spec(spec); spec.loader.exec_module(q)
class R:
    def __init__(self): self.data = {}
    def say(self, l): print(l, flush=True)
    def finish(self, c): return c
plan = json.load(open(os.path.join(root, q.PLAN)))
by = {k: s for k, s in zip(plan["suite"], plan["scenarios"])}
keys = q.chain(plan, "FLOW-CLIENT-OPERATE-01-S8@" + os.environ.get("SURFACE", "desktop"))
if os.environ.get("REVIEW"):
    q.PC_SETTINGS = {"workflow.delivery.worker_review_when": "always", "workflow.delivery.qa_by": "tool"}
    q.PROGRAM = {"key": "app", "build": "grep -q width sidebar.css", "test": "grep -q sidebar sidebar.css"}
if sys.platform == "darwin":
    class Screen:
        name = ""
        def __init__(self, size): pass
        def activate(self):
            import subprocess
            subprocess.run(["osascript", "-e", 'tell application "System Events" to set frontmost of (first process whose unix id is %d) to true' % r.app.pid])
            time.sleep(4)
        def shot(self, path):
            import subprocess
            if not r.app: return
            rows = [l.split() for l in subprocess.run([os.environ["WIN"], str(r.app.pid)], capture_output=True, text=True).stdout.splitlines()]
            rows = [x for x in rows if x[1] == "0" and float(x[3]) > 200 and float(x[2]) > 900]
            if rows: subprocess.run(["screencapture", "-x", "-o", "-l", rows[0][0], path])
        def close(self): pass
    q.desktop_binary = lambda root: "/private/tmp/claude-501/s/892704476423/scratchpad/desktop-own-home.sh"
    loaded = q.load

    def load(folder, rel, name):
        module = loaded(folder, rel, name)
        if name == "aopw_qa_sandbox" and os.environ.get("NORMAL"):
            module.binary = lambda root: "/private/tmp/claude-501/s/892704476423/scratchpad/bin/aop"
        if name == "aopw_qa_capture":
            module.Display = Screen
        return module
    q.load = load
for key in keys:
    for step in by[key]["steps"]:
        if step.get("target") == "main.main_panel.list_row[issues,*]":
            step["target"] = "main.main_panel.issues.issue_row[*]"
r = q.Runner(root, R())
plain_aop = r.aop


def aop(words, **more):
    # As the app opens it: Main belongs to the project folder.
    if words[0] == "main":
        words = ["call", "main.role.open", "--summary", words[-1], "--from", "app", "--workspace", r.sandbox.paths()["project"]]
    return plain_aop(words, **more)


r.aop = aop
reading = r.step


def open_side():
    code, tree = r.aop(["ui", "tree", "--depth", "9"], check=False)
    todo = [tree] if isinstance(tree, dict) else []
    while todo:
        n = todo.pop()
        if n.get("id", "").endswith(".side_toggle") and n.get("name_key") == "main_panel.side" and n.get("state") != "open":
            print("open drawer", r.aop(["ui", "act", "toggle_side", "--id", n["id"]], check=False))
        todo += n.get("children", [])


def step(index, step, mark):
    end = time.time() + (60 if step["do"] in ("read", "act") else 0)
    while True:
        try:
            return reading(index, step, mark)
        except q.Failed:
            if step["do"] == "read" and "main_panel.issues" in step.get("target", ""):
                open_side()
            if time.time() > end:
                raise
            time.sleep(1)
r.step = step


def enlist():
    paths = [p for p in sorted(glob.glob(os.path.join(here, "extensions/runners/*/v*.md")))
             if os.path.basename(os.path.dirname(p)) in runners]
    for path in paths:
        code, pv = r.aop(["call", "extension.runner.preview", "--path", path], check=False)
        print("preview", path, code, str(pv)[:200])
        if code == 0:
            code, ag = r.aop(["call", "extension.runner.agree", "--path", path, "--digest", pv["digest"],
                              "--runner", pv["runner"]], check=False)
            print("agree", code, ag)
    names = [os.path.basename(os.path.dirname(p)) for p in paths]
    roles = {n: [] for n in names + ["fake"]}
    roles.update({n: ["lead", "worker", "reviewer"] for n in runners})
    extra = []
    if os.environ.get("MAIN"):
        roles[runners[0]] = ["main"] + roles[runners[0]]
        extra = ["--main_runner", runners[0]]
    if os.environ.get("REVIEW"):
        if os.environ["REVIEW"] in roles:
            for held in roles.values():
                held[:] = [x for x in held if x != "reviewer"]
            roles[os.environ["REVIEW"]].append("reviewer")
    code, sr = r.aop(["call", "resource.choice.set_roles", "--roles", json.dumps(roles)] + extra, check=False)
    print("set_roles", code, sr)
    if os.environ.get("MAIN") and not os.environ.get("MAIN_FIRST"):
        print("main", r.aop(["main", "--summary", "first loop with a real Main"], check=False))


first = os.environ.get("MAIN_FIRST")
if first:
    q.EXPECT_WAIT = int(os.environ.get("EXPECT", "240"))
    if os.environ.get("SAY"):
        for step in by[keys[0]]["steps"]:
            if step["do"] == "type":
                step["text"] = os.environ["SAY"]
    opened = r.start_client
    enlisted = []

    def start_client(surface):
        if not enlisted:
            enlisted.append(True)
            enlist()
        got = opened(surface)
        time.sleep(int(os.environ.get("READY", "0")))
        return got
    r.start_client = start_client
try:
    prev = None
    for k in keys:
        if "S5" in k and not first:
            enlist()
        st, fail = r.scenario(by[k], fresh_needed=by[k].get("from") != prev)
        print(st, k, flush=True); prev = k
        if fail and "S8" in k and fail.get("qa_failure", {}).get("do") == "expect":
            want = {"work.report.received", "workspace.merge.done", "finish.check.needed"}
            end = time.time() + int(os.environ.get("WAIT", "1800"))
            seen = set()
            while time.time() < end and not want <= seen:
                code, tail = r.aop(["log", "tail", "--n", "5000"], check=False)
                recs = tail if isinstance(tail, list) else (tail or {}).get("records", []) if isinstance(tail, dict) else []
                seen = {x.get("name") for x in recs if isinstance(x, dict)}
                time.sleep(15)
            print("S8 after waiting:", "passed" if want <= seen else "missing " + ", ".join(sorted(want - seen)), flush=True)
            fail = None if want <= seen else fail
        if fail:
            print(json.dumps(fail)[:3000]); break
    print("sandbox", r.sandbox.paths())
finally:
    if os.environ.get("KEEP") != "1":
        r.close()
