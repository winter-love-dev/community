use aop_host_api::contain::PathRuleAccess;
use aop_host_api::launch::LaunchRole;
use aop_host_api::session_registry::RestoreGrade;
use aop_host_impl::launch::{Assembly, Harness, HarnessError, HarnessRequest};
use serde_json::{Value, json};

pub const FROM: (u32, u32, u32) = (2, 1, 336);
pub const BELOW: (u32, u32, u32) = (3, 0, 0);

pub struct ClaudeV2 {
    pub aop_command: String,
}

impl Default for ClaudeV2 {
    fn default() -> Self {
        ClaudeV2 {
            aop_command: "aop".to_string(),
        }
    }
}

pub fn version_in_range(compat: &str) -> bool {
    let parts: Vec<u32> = compat
        .trim_start_matches('v')
        .split('.')
        .filter_map(|p| p.parse().ok())
        .collect();
    match parts.len() {
        0 => false,
        1 | 2 => parts[0] == 2,
        _ => {
            let version = (parts[0], parts[1], parts[2]);
            version >= FROM && version < BELOW
        }
    }
}

fn hook(command: &str, event: &str, matcher: Option<&str>) -> Value {
    let mut entry = json!({"hooks": [{"type": "command", "command": format!("{command} hook claude {event}")}]});
    if let Some(m) = matcher {
        entry["matcher"] = json!(m);
    }
    entry
}

fn is_main(role: LaunchRole) -> bool {
    matches!(role, LaunchRole::Main | LaunchRole::Operator | LaunchRole::Front)
}

fn settings(command: &str, request: &HarnessRequest) -> Value {
    let mut hooks = serde_json::Map::new();
    let main_hooks = request.role == LaunchRole::Main;
    if main_hooks {
        hooks.insert(
            "SessionStart".into(),
            json!([hook(
                command,
                "SessionStart",
                Some("startup|resume|clear|compact")
            )]),
        );
        hooks.insert(
            "UserPromptSubmit".into(),
            json!([hook(command, "UserPromptSubmit", None)]),
        );
        hooks.insert(
            "PreToolUse".into(),
            json!([hook(command, "PreToolUse", Some("*"))]),
        );
        hooks.insert("Stop".into(), json!([hook(command, "Stop", None)]));
    } else {
        for event in ["SessionStart", "PostToolUse", "Stop", "Notification"] {
            hooks.insert(event.into(), json!([hook(command, event, None)]));
        }
        hooks.insert(
            "PreToolUse".into(),
            json!([hook(command, "PreToolUse", Some("*"))]),
        );
    }
    let mut out = json!({
        "syncClaudeAiSkills": false,
        "syncClaudeAiPlugins": false,
        "autoMemoryEnabled": false,
        "hooks": hooks,
        "statusLine": {"type": "command", "command": format!("{command} hook claude statusLine")},
    });
    if !is_main(request.role) {
        out["sandbox"] = json!({"enabled": true});
    }
    out
}

fn allowed_tools(request: &HarnessRequest) -> String {
    let allowed = vec!["mcp__aop".to_string()];
    if matches!(request.role, LaunchRole::Lead | LaunchRole::Worker) {
        let mut own = vec!["Read".to_string(), "Grep".to_string(), "Glob".to_string()];
        for rule in request
            .rules
            .iter()
            .filter(|r| r.access == PathRuleAccess::Write)
        {
            own.push(format!("Edit({}/**)", rule.path));
            own.push(format!("Write({}/**)", rule.path));
        }
        for check in &request.quick_checks {
            own.push(format!("Bash({check} *)"));
        }
        own.extend(allowed);
        return own.join(",");
    }
    allowed.join(",")
}

fn work_tools(request: &HarnessRequest, lead: bool) -> String {
    let mut tools = vec!["Read", "Grep", "Glob", "Edit", "Write"];
    if lead || !request.quick_checks.is_empty() {
        tools.push("Bash");
    }
    if lead {
        tools.push("Agent");
    }
    tools.join(",")
}

impl Harness for ClaudeV2 {
    fn assemble(&self, request: &HarnessRequest) -> Result<Assembly, HarnessError> {
        if request.runner != "claude" || !version_in_range(&request.compat) {
            return Err(HarnessError::NoRunner);
        }
        if matches!(request.role, LaunchRole::Shell | LaunchRole::Program) {
            return Err(HarnessError::RoleUndefined);
        }
        let dir = &request.files_dir;
        let settings_path = format!("{dir}/settings.json");
        let mcp_path = format!("{dir}/mcp.json");
        let mcp = json!({"mcpServers": {"aop": {"type": "stdio", "command": self.aop_command, "args": ["mcp", "--session", request.session]}}});
        let mut argv: Vec<String> = vec!["claude".into()];
        let mut flag = |name: &str, value: Option<&str>| {
            argv.push(name.to_string());
            if let Some(v) = value {
                argv.push(v.to_string());
            }
        };
        flag("--strict-mcp-config", None);
        flag("--mcp-config", Some(&mcp_path));
        flag("--permission-mode", Some("dontAsk"));
        flag("--setting-sources", Some("project"));
        flag("--settings", Some(&settings_path));
        flag("--allowedTools", Some(&allowed_tools(request)));
        match request.role {
            LaunchRole::Main | LaunchRole::Operator | LaunchRole::Front | LaunchRole::Resolver => {
                flag("--tools", Some(""));
                flag("--disable-slash-commands", None);
            }
            LaunchRole::Reviewer | LaunchRole::Check => {
                flag("--tools", Some("Read,Grep,Glob"));
                flag("--disallowedTools", Some("WebFetch,WebSearch,Agent"));
                flag("--disable-slash-commands", None);
            }
            LaunchRole::Worker => {
                flag("--tools", Some(&work_tools(request, false)));
                flag("--disallowedTools", Some("WebFetch,WebSearch,Agent"));
            }
            LaunchRole::Lead => {
                flag("--tools", Some(&work_tools(request, true)));
                flag("--disallowedTools", Some("WebFetch,WebSearch"));
            }
            LaunchRole::Shell | LaunchRole::Program => unreachable!(),
        }
        let (model, effort) = if request.role == LaunchRole::Check {
            (Some("haiku".to_string()), Some("low".to_string()))
        } else {
            (request.model.clone(), request.effort.clone())
        };
        if let Some(m) = &model {
            flag("--model", Some(m));
        }
        if let Some(e) = &effort {
            flag("--effort", Some(e));
        }
        argv.push(request.first_prompt.clone());
        let env_add = if is_main(request.role) {
            vec![(
                "CLAUDE_CODE_MAX_OUTPUT_TOKENS".to_string(),
                request.max_output_tokens.to_string(),
            )]
        } else {
            vec![(
                "BASH_MAX_OUTPUT_LENGTH".to_string(),
                request.output_cap.to_string(),
            )]
        };
        Ok(Assembly {
            argv,
            files: vec![
                (
                    settings_path,
                    serde_json::to_vec_pretty(&settings(&self.aop_command, request))
                        .unwrap_or_default(),
                ),
                (
                    mcp_path,
                    serde_json::to_vec_pretty(&mcp).unwrap_or_default(),
                ),
            ],
            env_add,
            env_pass: vec!["CLAUDE_CONFIG_DIR".to_string()],
            grade: RestoreGrade::Resume,
        })
    }
}
