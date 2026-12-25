"""Run automations of Aoper with a real runner on a scratch aop, and judge what they leave behind.

usage: python3 real_auto.py <aoper-wip root> <aoper-extensions root> <runner> [case ...]
cases: words (a named Operator answers), check (a script that changed asks again), hang (the runner is frozen: told once,
then failed, and its process is gone), awake (macOS: held awake only while a run works), schedule (a due schedule ends merged), hold (stops before the merge, the person merges), crash (aop is killed
while the worker runs), thread (a run that answers in words). Main is the fake runner, so only the work costs tokens.
Needs `cargo build -p aop -p aop_agent_fake` in the root. KEEP=1 keeps the scratch folder.
"""
import datetime, json, os, signal, subprocess, sys, time, traceback
ROOT, EXT, RUNNER = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
CASES = sys.argv[4:] or ["schedule", "hold", "crash", "thread"]
sys.path.insert(0, os.path.join(ROOT, "awc/aopw/dev"))
sys.dont_write_bytecode = True
import aopw_sandbox as sb, aopw_soak_loop as sl


class Res:
    as_json = False
    def say(self, line): print("  |", line, flush=True)
    def finish(self, code): return code


def say(*words): print(datetime.datetime.now().strftime("%H:%M:%S"), *words, flush=True)


sb.build = lambda root, res: True
WAIT = int(os.environ.get("WAIT", "420"))
FACTS = ("cause", "causes", "mode", "state", "reason", "work_ref", "result_line", "tokens")


class Loop(sl.Loop):
    pressed = 0

    def aop(self, *words):
        done = sb.client(ROOT, list(words))
        return done.returncode, (done.stdout + done.stderr).strip()

    def boot(self):
        state = os.path.join(self.paths["data"], "state"); os.makedirs(state)
        values = dict(sl.SETTINGS, **{"resource.pace.pacing_enabled": False, "workflow.supervisor.stall_after": "1m",
                                       "workflow.supervisor.tool_quiet_max": "5m", "automation.automation.gather_wait": "0s"})
        json.dump({"values": values}, open(state + "/settings.json", "w"))
        assert sb.up(ROOT, self.res) == 0
        self.ask("specification.profile.set_program", {"key": "app", "build": "grep -q width sidebar.css"})
        if RUNNER == "fake":
            self.open_main(); return
        folder = os.path.join(EXT, "extensions/runners", RUNNER)
        path = sorted(os.path.join(folder, n) for n in os.listdir(folder) if n.startswith("v") and n.endswith(".md"))[-1]
        code, out = self.aop("call", "extension.runner.preview", "--path", path)
        assert code == 0, out
        seen = json.loads(out)
        code, out = self.aop("call", "extension.runner.agree", "--path", path, "--digest", seen["digest"], "--runner", seen["runner"])
        assert code == 0, out
        self.roles("fake"); self.open_main()

    def roles(self, main):
        table = {"fake": ["main"] if main == "fake" else [], RUNNER: ["lead", "worker", "reviewer"] + (["main"] if main != "fake" else [])}
        code, out = self.aop("call", "resource.choice.set_roles", "--roles", json.dumps(table), "--main_runner", main)
        assert code == 0, out

    def go(self, seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(0.5); self.tick()
            if until and until(): return True
        return until is None

    def auto(self, **plan):
        base = dict(name="A", project="pc", mode="develop", instruction="", merge="merge", start={"kind": "manual"},
                    check={"kind": "always"}, notify=True, day_tokens=3000000, day_runs=20)
        base.update(plan)
        return self.ask("automation.automation.save", {"plan": base, "base": 0})

    def press(self, a):
        self.pressed += 1
        return self.ask("automation.automation.press", {"automation": a["id"], "revision": a["revision"], "record": "p%d" % self.pressed})

    def runs(self, a):
        found = self.ask("automation.automation.runs", {"automation": a["id"]})
        return found if isinstance(found, list) else found.get("runs", [])

    def state(self, a):
        found = self.runs(a)
        return found[0]["state"] if found else None

    def ended(self, a): return lambda: self.state(a) not in (None, "checking", "open")

    def workers(self):
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,args="], capture_output=True, text=True).stdout
        mark = os.path.join(self.paths["data"], "launch", "at-")
        rows = sorted({row.split(mark, 1)[1].split("/")[0].split()[0] for row in listed.splitlines() if mark in row and os.path.basename(row.split()[1]) != "aop"})
        if rows or RUNNER == "fake": return rows
        homes = [home(pid) for pid in self.runners()]
        return sorted({one for one in homes if os.path.realpath(self.paths["data"]) + "/places/" in one})

    def pids(self, session):
        """Every process of a session, by the folder it was started with."""
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,args="], capture_output=True, text=True).stdout
        mark = os.path.join(self.paths["data"], "launch", session)
        return [int(row.split()[0]) for row in listed.splitlines() if mark in row]

    def runners(self):
        """Every process of the runner on this PC; one whose words do not name its session is told by when it came."""
        listed = subprocess.run(["ps", "-axww", "-o", "pid=,args="], capture_output=True, text=True).stdout
        return {int(row.split()[0]) for row in listed.splitlines() if RUNNER in row and "real_auto" not in row and os.path.basename(row.split()[1]) != "aop"}

    def awake(self):
        listed = subprocess.run(["ps", "-axww", "-o", "args="], capture_output=True, text=True).stdout
        return [row for row in listed.splitlines() if row.endswith("caffeinate -i -w %d" % self.sandbox.daemon_pid())]

    def talks(self): return self.ask("desk.thread.list", {"all": True})

    def git(self, *words):
        return subprocess.run(["git", "-C", self.paths["project"], *words], capture_output=True, text=True).stdout.strip()

    def tell(self, a):
        for run in self.runs(a): say("   run", json.dumps({k: run.get(k) for k in FACTS}, ensure_ascii=False))
        for q in self.ask("specification.request.find", {"limit": 5}):
            say("   issue", q["id"], q["status"], q["title"], [r["locator"][:9] for r in q["results"]], q.get("failures"))
        for one in self.ask("alert.inbox.list"): say("   alert", one["state"], one["title"])
        say("   main", self.git("log", "--format=%h %an %s", "-6").replace("\n", " / "))


def once(loop, a, want, head):
    """The run is done once, its commit is on main, and the file says what was asked."""
    runs = loop.runs(a); css = loop.git("show", "main:sidebar.css")
    lines = loop.git("log", "--format=%H", head + "..main").splitlines()
    checks = {"one run": len(runs) == 1, "done": runs and runs[0]["state"] == "done",
              "commit on main": bool(runs) and bool(lines) and lines[0][:9] in (runs[0].get("result_line") or "-"),
              "one commit": len(lines) == 1, "change": want in css, "tokens counted": bool(runs) and (runs[0].get("tokens") or 0) > 0}
    say("   checks", json.dumps(checks)); return all(checks.values())


def task(width): return "In sidebar.css change the sidebar width to %dpx. Change nothing else." % width


def schedule(loop):
    head = loop.git("rev-parse", "main"); now = datetime.datetime.now(datetime.timezone.utc)
    minute = (now.minute + (2 if now.second > 40 else 1)) % 60
    a = loop.auto(name="Sidebar", instruction=task(240), day_runs=1,
                  start={"kind": "schedule", "when": {"repeat": "hourly", "minute": minute, "zone": "UTC"}})
    a = loop.ask("automation.automation.turn_on", {"automation": a["id"], "revision": a["revision"]})
    due = a["next_ms"] / 1000.0
    while time.time() < due: loop.go(1)
    loop.go(20, lambda: loop.state(a)); say("started", round(time.time() - due, 1), "s after it was due")
    loop.go(WAIT, loop.ended(a)); say("ended", round(time.time() - due), "s"); loop.go(3); loop.tell(a)
    return once(loop, a, "240px", head)


def hold(loop):
    head = loop.git("rev-parse", "main"); a = loop.auto(name="Hold", instruction=task(260), merge="before_merge")
    loop.press(a); loop.go(WAIT, loop.ended(a)); say("stopped:", loop.state(a)); loop.tell(a)
    kept = loop.git("rev-parse", "main") == head and loop.state(a) == "needs_person"
    issue = loop.runs(a)[0]["work_ref"].split(":", 1)[1]
    loop.ask("finish.change.merge", {"request_id": issue})
    loop.go(60, lambda: loop.state(a) == "done"); loop.go(3); loop.tell(a)
    say("   checks", json.dumps({"main untouched before": kept}))
    return once(loop, a, "260px", head) and kept


def crash(loop):
    head = loop.git("rev-parse", "main"); a = loop.auto(name="Crash", instruction=task(280)); loop.press(a)
    say("worker up", loop.go(60, loop.workers)); loop.go(6); loop.crash(); say("aop killed and started again")
    most = [0]
    def watch():
        most[0] = max(most[0], len(loop.workers())); return loop.ended(a)()
    loop.go(WAIT + 120, watch); loop.go(3); loop.tell(a); say("   workers at once at most", most[0])
    return once(loop, a, "280px", head) and most[0] <= 1


def thread(loop):
    a = loop.auto(name="Words", mode="thread", runner=RUNNER, instruction="Read sidebar.css and answer with the sidebar width only.")
    loop.press(a); loop.go(WAIT, loop.ended(a)); loop.tell(a); run = loop.runs(a)[0]
    return run["state"] == "done" and "px" in (run.get("result_line") or "") and (run.get("tokens") or 0) > 0


def check(loop):
    tools = os.path.join(loop.paths["project"], "tools"); os.makedirs(tools, exist_ok=True); script = os.path.join(tools, "list.sh")
    open(script, "w").write("echo pelican\n"); loop.ask("dispatch.loop.set", {"on": False})
    quiet = loop.auto(name="Quiet", mode="thread", runner=RUNNER, instruction="Say what is new.", check={"kind": "command", "command": "grep -q nothing-like-this sidebar.css"})
    loop.press(quiet); loop.go(30, loop.ended(quiet)); loop.tell(quiet); good = {"nothing new": loop.state(quiet) == "nothing_new"}
    a = loop.auto(name="Script", mode="thread", runner=RUNNER, instruction="The check found one word. Answer with only that word. Ask nothing back.",
                  start={"kind": "event", "events": ["issue_created"]}, check={"kind": "command", "command": "sh tools/list.sh"})
    on = lambda: loop.ask("automation.automation.turn_on", {"automation": a["id"], "revision": a["revision"]})
    on(); loop.ask("intake.issue.write", {"title": "first"}); loop.go(60, lambda: loop.state(a)); loop.go(WAIT, loop.ended(a))
    good["ran"] = loop.state(a) == "done" and "pelican" in (loop.runs(a)[0].get("result_line") or "")
    open(script, "w").write("echo walrus\n")
    loop.ask("intake.issue.write", {"title": "second"}); loop.go(60, lambda: len(loop.runs(a)) > 1); loop.go(5)
    good["asks again"] = (loop.state(a), loop.runs(a)[0]["reason"]) == ("stopped", "changed")
    on(); loop.ask("intake.issue.write", {"title": "third"}); loop.go(60, lambda: len(loop.runs(a)) > 2); loop.go(WAIT, loop.ended(a))
    good["runs again"] = loop.state(a) == "done" and "walrus" in (loop.runs(a)[0].get("result_line") or "")
    loop.tell(a); say("   checks", json.dumps(good)); return all(good.values())


def alive(pid):
    seen = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(seen) and not seen.startswith("Z")


def home(pid):
    """The folder a process works in."""
    seen = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True).stdout
    return next((os.path.realpath(row[1:]) for row in seen.splitlines() if row.startswith("n")), "")


def inside(pid, loop):
    """The process works in a folder of this scratch, so no session of the person is ever touched."""
    return home(pid).startswith(os.path.realpath(loop.scratch))


def hang(loop):
    a = loop.auto(name="Frozen", mode="thread", runner=RUNNER, instruction="Read sidebar.css line by line and tell what each line does, in 40 sentences.")
    before = {t["id"] for t in loop.talks()}; old = loop.runners(); loop.press(a); mine = lambda: [t for t in loop.talks() if t["id"] not in before and t.get("session")]
    loop.go(60, mine); session = mine()[0]["session"]; loop.go(15, lambda: loop.pids(session)); loop.go(3)
    born = sorted(loop.runners() - old); pids = loop.pids(session) or [p for p in born if inside(p, loop)]
    for pid in pids: os.kill(pid, signal.SIGSTOP)
    say("froze", pids, "in state", loop.state(a)); t = time.time()
    loop.go(300, loop.ended(a)); say("ended", round(time.time() - t), "s after"); loop.go(20); loop.tell(a); left = [pid for pid in pids if alive(pid)]
    good = {"froze": bool(pids), "stalled": loop.runs(a)[-1]["reason"] == "stalled", "process gone": not left}
    for pid in left: os.kill(pid, signal.SIGKILL)
    say("   checks", json.dumps(good)); return all(good.values())


def stop(loop):
    """The person stops a run at work: its worker ends, a restart brings none back, and moving the issue on finishes it."""
    head = loop.git("rev-parse", "main"); a = loop.auto(name="Stop", instruction=task(320)); loop.press(a)
    up = loop.go(60, loop.workers); loop.go(2); run = loop.runs(a)[0]; issue = run["work_ref"].split(":", 1)[1]
    loop.ask("work.automation.stop", {"run": run["id"]}); loop.go(10); good = {"worker was up": bool(up), "worker gone": not loop.workers()}
    loop.crash(); seen = [0]
    def watch(): seen[0] = max(seen[0], len(loop.workers()))
    loop.go(40, watch); good.update({"none after a restart": seen[0] == 0, "main untouched": loop.git("rev-parse", "main") == head, "stopped": loop.state(a) == "stopped"}); loop.tell(a)
    board = loop.ask("specification.board.read", {})["statuses"]; to = [one for one in board if one["category"] == "active"][0]
    say("   go on", json.dumps(loop.ask("intake.request.move", {"request_id": issue, "to": to.get("id") or to["name"]}))[:200])
    good["goes on to the merge"] = loop.go(WAIT, lambda: loop.git("rev-parse", "main") != head) is True
    say("   checks", json.dumps(good)); return all(good.values())


def awake(loop):
    if sys.platform != "darwin": return True
    loop.go(5); good = {"free before": not loop.awake()}
    a = loop.auto(name="Awake", mode="thread", runner=RUNNER, instruction="Read sidebar.css and answer with the sidebar width only.")
    held = []
    def look():
        held.append(len(loop.awake())); return loop.ended(a)()
    loop.press(a); loop.go(WAIT, look); loop.go(5)
    good.update({"held once": max(held) == 1, "free after": not loop.awake()}); loop.tell(a)
    say("   checks", json.dumps(good)); return all(good.values())


def words(loop):
    one = loop.ask("automation.operator.save", {"plan": {"name": "Reader", "role": "You answer questions about this project in one line.", "project": "pc", "runner": RUNNER}, "base": 0})
    say("operator", json.dumps(one)[:300]); before = {t["id"] for t in loop.talks()}
    said = loop.ask("work.thread.open", {"kind": "answer", "target": "operator:" + one["id"], "goal": "How wide is the sidebar in sidebar.css? Answer with the number."})
    say("said", json.dumps(said)[:300]); loop.go(WAIT, lambda: any(t["state"] in ("idle", "failed", "done", "needs_person") for t in loop.talks() if t["id"] not in before))
    new = [t for t in loop.talks() if t["id"] not in before]; say("   talk", json.dumps(new, ensure_ascii=False)[:900])
    return bool(new) and new[0]["state"] == "idle" and "200" in json.dumps(new)


if __name__ == "__main__":
    loop = Loop(ROOT, sb, Res(), {"parallel": True, "tasks": 0, "keep": os.environ.get("KEEP") == "1"}); result = {}
    try:
        loop.boot(); say("scratch", loop.scratch); loop.go(32); loop.ask("dispatch.loop.set", {"on": True})
        for name in sorted(CASES, key=lambda name: name == "check"):
            say("==", name)
            try: result[name] = "passed" if globals()[name](loop) else "FAILED"
            except Exception: traceback.print_exc(); result[name] = "FAILED"
            say("==", name, result[name])
    finally:
        print("LOG", open(loop.paths["log"]).read()[-2500:]); print("RESULT", RUNNER, json.dumps(result), flush=True)
        loop.close()
