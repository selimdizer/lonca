#!/bin/sh
# Herdr action: open a tab in this workspace running a new lead (`lonca lead --new`), in the focused pane's folder.
set -eu
H=${HERDR_BIN_PATH:-herdr}
cwd=$(printf '%s' "${HERDR_PLUGIN_CONTEXT_JSON:-{\}}" | python3 -I -c 'import json,sys; c=json.load(sys.stdin); print(c.get("focused_pane_cwd") or "")')
[ -n "$cwd" ] || cwd=$HOME
open_pane() {
  set -- --cwd "$cwd" --label lead --focus
  [ -n "${HERDR_WORKSPACE_ID:-}" ] && set -- "$@" --workspace "$HERDR_WORKSPACE_ID"
  "$H" tab create "$@" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(d["result"]["root_pane"]["pane_id"])'
}
start() {   # Herdr types this shell text in the pane.
  pane=$(open_pane)
  [ -n "$pane" ] || { echo "lonca: could not read the new tab's pane id" >&2; exit 1; }
  "$H" pane run "$pane" "$1"
}
quoted() { python3 -I -c 'import shlex, sys; print(shlex.join(sys.argv[1:]))' "$@"; }

if "$HOME/lonca/bin/lonca-project" --marker "$cwd" >/dev/null; then
  # Resolved here, not in the pane: LONCA_LEAD_CMD is Herdr's, and an error shows before a tab opens.
  if ! line=$(cd "$cwd" && "$HOME/lonca/bin/lonca" lead --new --print); then
    # Nobody sees an action's stderr. Asked again, so the lines above stay free of warnings.
    rc=0
    why=$(cd "$cwd" && "$HOME/lonca/bin/lonca" lead --new --print 2>&1) || rc=$?
    "$H" notification show "Lonca: no lead started" --body "$why" || :
    exit "$rc"
  fi
  start "$line"
  exit
fi
set -f
set -- ${LONCA_LEAD_CMD:-claude}
set +f
case ${1##*/} in
  codex) ;;
  *)
    # This one session receives a startup notice. Ordinary sessions need no global hook.
    settings='{"hooks":{"SessionStart":[{"matcher":"startup","hooks":[{"type":"command","command":"\"$HOME/lonca/bin/lonca\" outside-session"}]}]}}'
    set -- "$@" --settings "$settings" \
      --append-system-prompt "When asked to set this folder up for Lonca, follow $HOME/lonca/skills/lonca/SKILL.md." ;;
esac
line=$(quoted "$@")
start "$line"
