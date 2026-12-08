#!/usr/bin/env bash
# PreToolUse(Bash) guard: when a `git commit` stages API source (api/*.py or
# api/templates/*.html) without staging a docs file (CLAUDE.md, .claude/rules/, ARCHITECTURE.md,
# ARCHAEOLOGY.md, docs/), deny the tool call and tell Claude to update the docs first
# (or ack [skip-docs]).
#
# Only the agent-driven path: this is a Claude Code hook, so it fires when
# committing THROUGH Claude, not on a bare terminal `git commit`. Deterministic
# detection here; the doc *writing* is done by Claude acting on the deny reason.
#
# Input: tool-call JSON on stdin. Output: nothing (exit 0 = allow) or a
# PreToolUse deny JSON. Fail-open on any error — never block on a hook bug.
set -u

project="${CLAUDE_PROJECT_DIR:-.}"
cd "$project" 2>/dev/null || exit 0

# Pull the command being run. jq if present, else a tolerant grep fallback.
payload="$(cat)"
# Judge the index of the repo the commit RUNS in: an app submodule (apps/<name>)
# carries its own CLAUDE.md / ARCHITECTURE.md and its own index; the parent's
# staging area says nothing about it (commit_repo.py).
repo="$(printf '%s' "$payload" | python3 "$(dirname "$0")/commit_repo.py" "$project" 2>/dev/null)"
if [ -n "$repo" ]; then cd "$repo" 2>/dev/null || exit 0; fi
# Prefer cmdscan: it strips heredoc BODIES, so a script that merely mentions
# "git commit" is not read as running one. Quoted strings are deliberately kept
# — the [skip-docs] opt-out lives inside the quoted commit message.
cmd="$(printf '%s' "$payload" | python3 "$(dirname "$0")/cmdscan.py" 2>/dev/null)"
if [ -n "$cmd" ]; then
  :
elif command -v jq >/dev/null 2>&1; then
  cmd="$(printf '%s' "$payload" | jq -r '.tool_input.command // empty' 2>/dev/null)"
else
  cmd="$(printf '%s' "$payload" | grep -o '"command"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*:[[:space:]]*"//; s/"$//')"
fi

# Only care about git commits: `git commit` or `git -C <dir> commit` (a submodule
# commit from the parent). No `if` filter in settings.json — `Bash(git commit*)`
# cannot see the -C form, so the narrowing lives here.
[[ $cmd =~ git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+commit ]] || exit 0

# Explicit opt-out token in the commit message.
case "$cmd" in
  *"[skip-docs]"*) exit 0 ;;
esac

staged="$(git diff --cached --name-only 2>/dev/null)"
[ -n "$staged" ] || exit 0

has_src="$(printf '%s\n' "$staged" | grep -E '^api/.*\.py$|^api/templates/.*\.html$' || true)"
[ -n "$has_src" ] || exit 0

docs_re='^CLAUDE\.md$|^ARCHITECTURE\.md$|^ARCHAEOLOGY\.md$|^docs/|^\.claude/(rules|skills)/'
has_docs="$(printf '%s\n' "$staged" | grep -E "$docs_re" || true)"
[ -n "$has_docs" ] && exit 0

reason="This commit stages API source (api/*.py or api/templates/*.html) but no docs file"
reason+=" (CLAUDE.md, .claude/rules/*.md, ARCHITECTURE.md, ARCHAEOLOGY.md, docs/). Before"
reason+=" committing: review the staged diff (git diff --cached) and, if routes / pipelines /"
reason+=" schemas / data files / naming changed, write the detail into ARCHITECTURE.md (present"
reason+=" design: mechanisms, measurements, traps) or ARCHAEOLOGY.md (a fixed bug / history) and"
reason+=" \`git add\` it. CLAUDE.md and .claude/rules/*.md are an INDEX, not the place for"
reason+=" detail: touch one only for a new route, file, rule or term, and then with ONE short"
reason+=" line pointing at the ARCHITECTURE.md section (pre-commit rejects any of them over"
reason+=" 25000 chars). If no docs change is warranted, add the literal token [skip-docs] to"
reason+=" the commit message. Then re-run the commit."

if command -v jq >/dev/null 2>&1; then
  jq -n --arg r "$reason" \
    '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
else
  # jq absent — emit the JSON directly (reason has no embedded quotes/newlines).
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$reason"
fi
exit 0
