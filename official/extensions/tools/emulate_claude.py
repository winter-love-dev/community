#!/usr/bin/env python3
import json, os, re, subprocess, sys, time
log = open("/tmp/fakeclaude.%d.log" % os.getpid(), "w")
def say(*a):
    print(*a, file=log, flush=True)
argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("2.1.400 (Claude Code)"); sys.exit(0)
def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None
settings = json.load(open(opt("--settings")))
mcp = json.load(open(opt("--mcp-config")))["mcpServers"]["aop"]
say("argv", argv)
def hook(event, payload):
    entries = settings["hooks"].get(event) or []
    if not entries:
        return None
    cmd = entries[0]["hooks"][0]["command"]
    payload = dict(payload, hook_event_name=event, session_id="fake", cwd=os.getcwd())
    done = subprocess.run(["sh", "-c", cmd], input=json.dumps(payload), capture_output=True, text=True)
    say("hook", event, done.returncode, repr(done.stdout.strip()), done.stderr.strip()[-300:])
    return done
hook("SessionStart", {"source": "startup"})
server = subprocess.Popen([mcp["command"]] + mcp["args"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
ids = [0]
def rpc(method, params=None, note=False):
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None: msg["params"] = params
    if not note:
        ids[0] += 1; msg["id"] = ids[0]
    server.stdin.write(json.dumps(msg) + "\n"); server.stdin.flush()
    if note: return None
    return json.loads(server.stdout.readline())
say("init", rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "fake", "version": "0"}}))
rpc("notifications/initialized", note=True)
tools = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
say("tools", tools)
def tool(name, args):
    pre = hook("PreToolUse", {"tool_name": "mcp__aop__" + name, "tool_input": args})
    if pre is not None and (pre.returncode == 2 or "deny" in pre.stdout):
        say("denied", name); return None
    out = rpc("tools/call", {"name": name, "arguments": args})
    say("call", name, json.dumps(out)[:600])
    res = out.get("result", {})
    if res.get("isError"): return None
    try: return json.loads(res["content"][0]["text"])
    except Exception: return res
if "intake_request_classify" in tools:
    hook("UserPromptSubmit", {"prompt": "hello"})
    say("main pre-tool", hook("PreToolUse", {"tool_name": "mcp__aop__observe_progress_read", "tool_input": {}}).stdout)
    say("main bash", hook("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "ls"}}).stdout)
    if not os.path.exists("/tmp/emu/interrupt"):
        hook("Stop", {"stop_hook_active": False})
    for line in sys.stdin:
        text = line.replace("\x1b[200~", "").replace("\x1b[201~", "").strip()
        say("heard", repr(text))
        if not text or text.startswith("aop:"):
            continue
        told = hook("UserPromptSubmit", {"prompt": text}).stdout
        if "A session rests on this question" in told:
            tool("work_card_answer_text", {"input_record": re.search(r"pm-\w+", told).group(0)})
            hook("Stop", {"stop_hook_active": False})
            continue
        got = tool("intake_request_receive", {"routing_text": text, "text_hash": "h1"})
        if got and got.get("request_id"):
            tool("intake_request_classify", {"request_id": got["request_id"], "as": "goal", "title": "Widen the sidebar", "body": ["Only the default width changes"], "criteria": ["Long names fit in the sidebar"]})
        hook("Stop", {"stop_hook_active": False})
    time.sleep(600); sys.exit(0)
card = tool("work_session_start", {}) or {}
say("card", json.dumps({k: card.get(k) for k in ("item", "criteria", "packet")}))
criteria = [c["id"] if isinstance(c, dict) else c for c in (card.get("criteria") or [])]
if "intake_plan_submit" in tools:
    goal = (card.get("item") or {}).get("goal")
    plan = json.load(open(os.path.join(os.environ.get("AOPW_FAKE_DIR", "."), "lead_plan_two.json")))["turns"][0]["tools"][2]["fields"]
    def sub(v):
        if v == "$criteria": return criteria
        if v == "$goal": return goal
        if isinstance(v, dict): return {k: sub(x) for k, x in v.items()}
        if isinstance(v, list): return [sub(x) for x in v]
        return v
    tool("intake_plan_submit", sub(plan))
    tool("work_report_post", {"kind": "result", "text": "plan submitted", "criteria": criteria})
else:
    if os.path.exists("/tmp/emu/ask") and "work_report_post" in tools:
        tool("work_report_post", {"kind": "needs_person", "text": "How wide should the sidebar be?"})
        hook("Stop", {"stop_hook_active": False})
        line = sys.stdin.readline()
        say("woken", repr(line))
        say("answer", hook("UserPromptSubmit", {"prompt": line.strip()}).stdout)
    title = (card.get("item") or {}).get("title", "task")
    path = os.path.join(os.getcwd(), "fake", title.replace(" ", "_") + ".txt")
    pre = hook("PreToolUse", {"tool_name": "Write", "tool_input": {"file_path": path, "content": "x"}})
    say("write allowed", pre.returncode if pre else None)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("done by fake claude\n")
    subprocess.run(["git", "add", "-A"]); subprocess.run(["git", "commit", "-qm", "fake claude: " + title])
    tool("work_report_post", {"kind": "result", "text": "one change committed", "criteria": criteria})
stop = hook("Stop", {"stop_hook_active": False})
time.sleep(600)
