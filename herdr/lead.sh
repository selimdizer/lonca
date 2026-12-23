#!/bin/sh
# Herdr action: open a tab in this workspace running the lead, in the focused pane's folder.
set -eu
H=${HERDR_BIN_PATH:-herdr}
cwd=$(printf '%s' "${HERDR_PLUGIN_CONTEXT_JSON:-{\}}" | python3 -I -c 'import json,sys; c=json.load(sys.stdin); print(c.get("focused_pane_cwd") or "")')
[ -n "$cwd" ] || cwd=$HOME
open_pane() {
  set -- --cwd "$cwd" --label lead --focus
  [ -n "${HERDR_WORKSPACE_ID:-}" ] && set -- "$@" --workspace "$HERDR_WORKSPACE_ID"
  "$H" tab create "$@" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(d["result"]["root_pane"]["pane_id"])'
}
start() {
  # Herdr types shell text in the pane, joining its operands with spaces.
  lead_line=$(python3 -I -c 'import shlex, sys; print(shlex.join(sys.argv[1:]))' "$@")
  pane=$(open_pane)
  [ -n "$pane" ] || { echo "lonca: could not read the new tab's pane id" >&2; exit 1; }
  "$H" pane run "$pane" "$lead_line"
}

if [ -n "${LONCA_LEAD_CMD:-}" ]; then
  set -f
  set -- $LONCA_LEAD_CMD
  set +f
  program=${1:-}
  case ${program##*/} in
    codex)
      if marker=$("$HOME/lonca/bin/lonca-project" --marker "$cwd"); then
        f=$("$HOME/lonca/bin/deja-scope" "$cwd")
        if ! git -C "$cwd" rev-parse --show-toplevel >/dev/null 2>&1; then
          # Let Codex discover the project's AGENTS.md, which points to the installed rules.
          override=$(python3 -I -c 'import json, sys; from pathlib import Path; print("project_root_markers=" + json.dumps([Path(sys.argv[1]).name]))' "$marker")
          set -- "$@" -c "$override"
        fi
        start env DEJA_POLICY_FILE="$f" "$@"
      else
        start "$@"
      fi
      exit ;;
  esac
fi
if role=$("$HOME/lonca/bin/lonca-project" --claude-agent lead "$cwd"); then
  f=$("$HOME/lonca/bin/deja-scope" "$cwd")
  w=$("$HOME/lonca/bin/lonca-project" --context-window "$cwd")   # explicit compact window for the Claude lead (lonca#1960)
  cmd=${LONCA_LEAD_CMD:-claude --agent $role}
  # `claude --agent` does not apply the role file's `effort:` itself. An --effort in LONCA_LEAD_CMD wins.
  case " $cmd " in
    *" --effort "*|*" --effort="*) ;;
    *" --agent $role "*|*" --agent=$role "*)
      effort=$("$HOME/lonca/bin/lonca-project" --claude-effort lead "$cwd") || exit 2
      [ -z "$effort" ] || cmd="${cmd%% --agent*} --effort $effort --agent${cmd#* --agent}" ;;
  esac
  start env DEJA_POLICY_FILE="$f" ${w:+CLAUDE_CODE_AUTO_COMPACT_WINDOW=$w} $cmd
else
  # This one session receives a startup notice. Ordinary sessions need no global hook.
  settings='{"hooks":{"SessionStart":[{"matcher":"startup","hooks":[{"type":"command","command":"\"$HOME/lonca/bin/lonca\" outside-session"}]}]}}'
  start ${LONCA_LEAD_CMD:-claude} --settings "$settings" \
    --append-system-prompt "When asked to set this folder up for Lonca, follow $HOME/lonca/skills/lonca/SKILL.md."
fi
