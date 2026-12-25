use std::cell::Cell;
use std::rc::Rc;

use aop_agent_claude::{ClaudeV2, version_in_range};
use aop_communication_api::session_queue::{Boundary, Grade, SendAsk, SessionQueueApi, Urgency};
use aop_communication_impl::session_queue::{
    Actor, Directory, Queue, SessionRef, Status, default_settings as queue_settings,
};
use aop_host_api::contain::{ContainApi, Profile, Verdict as CVerdict};
use aop_host_api::launch::LaunchRole;
use aop_host_api::main_guard::{
    DenyReason, MainGuardApi, ToolCall, ToolClass, Verdict, Wake, WakeAnswer,
};
use aop_host_impl::contain::{Config as CConfig, Contain, Role, SessionInfo, Size};
use aop_host_impl::launch::{Assembly, Harness, HarnessError, HarnessRequest};
use aop_host_impl::main_guard::{Config as GConfig, MainGuard, default_settings};

fn request(role: LaunchRole) -> HarnessRequest {
    HarnessRequest {
        role,
        runner: "claude".into(),
        compat: "2.1.340".into(),
        model: Some("m".into()),
        effort: Some("low".into()),
        session: "s1".into(),
        hook_token: "t".into(),
        first_prompt: "aop: start s1".into(),
        folder: "/places/s1".into(),
        read_only: false,
        rules: vec![aop_host_api::contain::PathRule {
            path: "/places/s1".into(),
            access: aop_host_api::contain::PathRuleAccess::Write,
            why: "K1".into(),
        }],
        main_tools: vec!["aop_threads".into()],
        files_dir: "/run/launch/s1".into(),
        quick_checks: vec!["cargo check".into()],
        max_output_tokens: 4000,
        output_cap: 30_000,
    }
}

fn assemble(role: LaunchRole) -> Assembly {
    ClaudeV2::default().assemble(&request(role)).unwrap()
}

fn value_of<'a>(argv: &'a [String], flag: &str) -> Option<&'a str> {
    argv.iter()
        .position(|a| a == flag)
        .and_then(|i| argv.get(i + 1))
        .map(String::as_str)
}

fn settings_of(a: &Assembly) -> serde_json::Value {
    let bytes = &a
        .files
        .iter()
        .find(|(n, _)| n.ends_with("settings.json"))
        .unwrap()
        .1;
    serde_json::from_slice(bytes).unwrap()
}

#[test]
fn a1_main_has_no_builtin_tools() {
    let a = assemble(LaunchRole::Main);
    assert_eq!(value_of(&a.argv, "--tools"), Some(""));
    assert_eq!(value_of(&a.argv, "--allowedTools"), Some("mcp__aop"));
    assert_eq!(value_of(&a.argv, "--permission-mode"), Some("dontAsk"));
    assert!(a.argv.contains(&"--strict-mcp-config".to_string()));
    assert!(a.argv.contains(&"--disable-slash-commands".to_string()));
    assert!(
        a.argv
            .iter()
            .all(|x| !["Read", "Bash", "Grep"].contains(&x.as_str()))
    );
    assert_eq!(
        a.env_add,
        vec![(
            "CLAUDE_CODE_MAX_OUTPUT_TOKENS".to_string(),
            "4000".to_string()
        )]
    );
    let hooks = settings_of(&a)["hooks"].clone();
    for event in ["SessionStart", "UserPromptSubmit", "PreToolUse", "Stop"] {
        assert!(hooks.get(event).is_some(), "{event}");
    }
    assert!(settings_of(&a).get("sandbox").is_none());
}

fn guard() -> (MainGuard, Rc<Cell<u64>>) {
    let time = Rc::new(Cell::new(1_000));
    let seen = time.clone();
    let cfg = GConfig {
        settings: default_settings(),
        settings_rev: "r1".into(),
        allowlist: vec![
            ("aop_threads".into(), ToolClass::AopRead),
            ("aop_thread_create".into(), ToolClass::AopHandoff),
        ],
        supported: vec![("claude".to_string(), "2.".into())],
        front_allowlist: vec![],
    };
    (MainGuard::new(cfg, Box::new(move || seen.get())), time)
}

fn call(g: &MainGuard, tool: &str) -> Verdict {
    g.main_check_tool(ToolCall {
        session: "m1".into(),
        turn: 1,
        tool: tool.into(),
        at_mono: 1_000,
    })
    .unwrap()
}

#[test]
fn a2_a3_main_hook_denies_loosened_tools_and_budget() {
    let (mut g, _) = guard();
    g.candidate("m1", "a1", "claude", "2.1.340", "r1");
    g.main_attest("m1".into(), "claude".into(), "r1".into())
        .unwrap();
    g.main_wake(Wake {
        session: "m1".into(),
        event_id: "e1".into(),
        kind: "alert".into(),
    })
    .unwrap();
    assert_eq!(
        call(&g, "Read"),
        Verdict::Deny(DenyReason::OutsideAllowlist)
    );
    assert_eq!(call(&g, "aop_threads"), Verdict::Allow);
    assert_eq!(call(&g, "aop_threads"), Verdict::Allow);
    assert_eq!(
        call(&g, "aop_threads"),
        Verdict::Deny(DenyReason::OverBudget)
    );
    let events = g.take_events();
    assert!(events.iter().any(
        |e| e.name == "host.main_tool.denied" && e.field("reason") == Some("outside_allowlist")
    ));
    assert!(matches!(
        g.main_wake(Wake {
            session: "m1".into(),
            event_id: "e2".into(),
            kind: "x".into()
        }),
        Ok(WakeAnswer::Held(1))
    ));
}

#[test]
fn a4_no_hooks_no_attest() {
    let (g, time) = guard();
    g.candidate("m1", "a1", "claude", "2.1.340", "r1");
    time.set(time.get() + 11_000);
    assert_eq!(g.tick(), vec!["m1".to_string()]);
    assert!(!g.is_guarded("m1"));
    assert!(
        g.take_events()
            .iter()
            .any(|e| e.name == "host.main_guard.unguarded")
    );
}

fn contain() -> Contain {
    let mut c = Contain::new(
        CConfig::new("/home/p", "/run/aop", "/data/aop"),
        Box::new(|| 1_000),
    );
    c.register(SessionInfo {
        id: "w1".into(),
        track: "T1".into(),
        role: Role::Worker,
        profile: Profile::Normal,
        shell_reads: false,
        worktree: "/places/w1".into(),
        temp: "/tmp/w1".into(),
        track_notes: None,
        quick_checks: vec!["cargo check".into()],
        task: "u1".into(),
        size: Size::Xs,
        scope: vec!["/places/w1".into()],
        own_paths: Vec::new(),
    });
    c
}

#[test]
fn a5_a6_worker_launch_and_pre_tool_denials() {
    let a = assemble(LaunchRole::Worker);
    assert_eq!(value_of(&a.argv, "--permission-mode"), Some("dontAsk"));
    let allowed = value_of(&a.argv, "--allowedTools").unwrap();
    assert!(
        allowed.contains("Bash(cargo check *)")
            && allowed.contains("Edit(/places/s1/**)")
            && allowed.contains("mcp__aop")
    );
    assert!(!allowed.contains("cargo build") && !allowed.contains("cargo test"));
    assert!(
        value_of(&a.argv, "--disallowedTools")
            .unwrap()
            .contains("Agent")
    );
    assert_eq!(settings_of(&a)["sandbox"]["enabled"], true);
    assert_eq!(a.env_add[0].0, "BASH_MAX_OUTPUT_LENGTH");
    let c = contain();
    let ask = |tool: &str, target: Option<&str>, cmd: Option<&str>| {
        c.contain_check_tool(
            "w1".into(),
            tool.into(),
            target.map(String::from),
            cmd.map(String::from),
        )
        .unwrap()
    };
    assert!(matches!(
        ask("shell", None, Some("cargo build")),
        CVerdict::Deny(_)
    ));
    assert!(matches!(
        ask("write", Some("/projects/main/x.rs"), None),
        CVerdict::Deny(_)
    ));
    assert_eq!(ask("write", Some("/places/w1/x.rs"), None), CVerdict::Allow);
}

#[test]
fn a7_reviewer_has_no_edit() {
    let a = assemble(LaunchRole::Reviewer);
    assert_eq!(value_of(&a.argv, "--tools"), Some("Read,Grep,Glob"));
    assert_eq!(value_of(&a.argv, "--allowedTools"), Some("mcp__aop"));
    assert!(!a.argv.iter().any(|x| x.contains("Edit")));
    let resolver = assemble(LaunchRole::Resolver);
    assert_eq!(value_of(&resolver.argv, "--tools"), Some(""));
}

struct Dir;

impl Directory for Dir {
    fn find(&self, session: &str) -> Option<SessionRef> {
        Some(SessionRef {
            project: "p1".into(),
            parent: if session == "l1" {
                Some("main".into())
            } else {
                Some("l1".into())
            },
            main: session == "main",
            status: Status::Alive,
            generation: 1,
        })
    }
}

#[test]
fn a8_lead_stop_hook_takes_the_card_once() {
    let a = assemble(LaunchRole::Lead);
    let stop = settings_of(&a)["hooks"]["Stop"][0]["hooks"][0]["command"]
        .as_str()
        .unwrap()
        .to_string();
    assert_eq!(stop, "aop hook claude Stop");
    let path = std::env::temp_dir().join(format!("aop-claude-a8-{}.db", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let actor = Actor {
        id: "main".into(),
        grade: Grade::Main,
        project: "p1".into(),
        attempt: None,
    };
    let mut q = Queue::open(
        path.to_str().unwrap(),
        queue_settings(),
        Box::new(Dir),
        Box::new(|| 5),
        actor,
    )
    .unwrap();
    q.queue_send(SendAsk {
        send_id: "card1".into(),
        to: "l1".into(),
        urgency: Urgency::Queue,
        note: "a worker's change merged".into(),
        ..Default::default()
    })
    .unwrap();
    let first = q.queue_take("l1".into(), 1, Boundary::TurnEnd).unwrap();
    assert_eq!(first.len(), 1);
    assert_eq!(first[0].note, "a worker's change merged");
    assert!(
        q.queue_take("l1".into(), 1, Boundary::TurnEnd)
            .unwrap()
            .is_empty()
    );
    let _ = std::fs::remove_file(&path);
}

#[test]
fn a9_session_fixed_cost() {
    type R = LaunchRole;
    for role in [
        R::Main,
        R::Operator,
        R::Resolver,
        R::Lead,
        R::Worker,
        R::Reviewer,
        R::Check,
    ] {
        let a = assemble(role);
        assert_eq!(value_of(&a.argv, "--setting-sources"), Some("project"));
        let s = settings_of(&a);
        assert_eq!(s["syncClaudeAiSkills"], false);
        assert_eq!(s["syncClaudeAiPlugins"], false);
        assert_eq!(s["autoMemoryEnabled"], false);
    }
    let worker = assemble(R::Worker);
    assert_eq!(
        value_of(&worker.argv, "--tools"),
        Some("Read,Grep,Glob,Edit,Write,Bash")
    );
    let mut quiet = request(R::Worker);
    quiet.quick_checks.clear();
    let bare = ClaudeV2::default().assemble(&quiet).unwrap();
    assert_eq!(
        value_of(&bare.argv, "--tools"),
        Some("Read,Grep,Glob,Edit,Write")
    );
    let lead = assemble(R::Lead);
    assert_eq!(
        value_of(&lead.argv, "--tools"),
        Some("Read,Grep,Glob,Edit,Write,Bash,Agent")
    );
    assert!(!lead.argv.contains(&"--disable-slash-commands".to_string()));
    for role in [R::Reviewer, R::Check] {
        assert!(
            assemble(role)
                .argv
                .contains(&"--disable-slash-commands".to_string())
        );
    }
}

#[test]
fn roles_check_and_versions() {
    let check = assemble(LaunchRole::Check);
    assert_eq!(value_of(&check.argv, "--model"), Some("haiku"));
    assert_eq!(value_of(&check.argv, "--effort"), Some("low"));
    let operator = assemble(LaunchRole::Operator);
    assert_eq!(value_of(&operator.argv, "--tools"), Some(""));
    let lead = assemble(LaunchRole::Lead);
    assert!(
        !value_of(&lead.argv, "--disallowedTools")
            .unwrap()
            .contains("Agent")
    );
    assert_eq!(lead.argv.last().unwrap(), "aop: start s1");
    for (v, ok) in [
        ("2.1.336", true),
        ("2.1.335", false),
        ("3.0.0", false),
        ("2.5.0", true),
        ("v2", true),
        ("1.9.0", false),
    ] {
        assert_eq!(version_in_range(v), ok, "{v}");
    }
    let mut r = request(LaunchRole::Shell);
    assert_eq!(
        ClaudeV2::default().assemble(&r).unwrap_err(),
        HarnessError::RoleUndefined
    );
    r.role = LaunchRole::Worker;
    r.compat = "3.1.0".into();
    assert_eq!(
        ClaudeV2::default().assemble(&r).unwrap_err(),
        HarnessError::NoRunner
    );
    r.runner = "codex".into();
    r.compat = "2.1.340".into();
    assert_eq!(
        ClaudeV2::default().assemble(&r).unwrap_err(),
        HarnessError::NoRunner
    );
}
