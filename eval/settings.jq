del(.autoMode, .statusLine) |
.hooks |= (del(.Notification, .PermissionRequest) | .Stop |= map(select(any(.hooks[]; .command | test("agent-notify")) | not))) |
.permissions.defaultMode = "dontAsk" |
.permissions.allow = ["Read", "Glob", "Grep", "WebFetch", "WebSearch", "ToolSearch", "Skill", "Agent", "TaskStop", "Monitor",
  "Bash(gh pr view:*)", "Bash(gh pr list:*)", "Bash(gh pr diff:*)", "Bash(gh pr checks:*)", "Bash(gh issue view:*)",
  "Bash(gh issue list:*)", "Bash(gh search:*)", "Bash(gh run view:*)", "Bash(gh run list:*)",
  "Bash(gh label list:*)", "Bash(gh repo view:*)", "Bash(playwright-cli:*)",
  ("Edit(/" + $R + "/runs/**)"), ("Write(/" + $R + "/runs/**)")] |
.permissions.deny += ["Bash(git push:*)", "Bash(gh api:*)", "Bash(gio trash:*)", "Bash(git gtr:*)", "Bash(git worktree:*)",
  "EnterWorktree"] |
.sandbox.network.allowedDomains -= ["github.com", "*.github.com"] |
.sandbox.filesystem.allowWrite = [($R + "/runs"), "~/.cache", "~/.cargo", "~/.rustup", "/tmp/claude-1000"]
