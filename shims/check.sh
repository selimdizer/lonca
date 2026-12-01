#!/bin/sh
# Self-check: sh ~/lonca/shims/check.sh
S=$(dirname "$(readlink -f "$0")"); fail=0
# A regression should fail the test without forwarding a mutating test case to a real CLI.
stubs=$(mktemp -d) repo=$(mktemp -d)
trap 'rm -f "$stubs/git" "$stubs/gh" "$stubs/pkill" "$stubs/docker" "$stubs/hc" && rmdir "$stubs"; rm -rf "$repo"' EXIT
for n in git gh pkill; do
  echo '#!/bin/sh' > "$stubs/$n"
  echo 'exit 0' >> "$stubs/$n"
  chmod +x "$stubs/$n"
done
# The git stub answers the guard's alias and built-in lookups with the real git; aliases live only in a throwaway repo's config.
for d in $(printf '%s' "$PATH" | tr ':' ' '); do
  [ -x "$d/git" ] && [ "$(basename "$(readlink -f "$d/git")")" != guard ] && { realgit=$d/git; break; }
done
printf '#!/bin/sh\ncase " $* " in *" config --get alias."*|" --list-cmds="*) exec %s "$@" ;; esac\nexit 0\n' "$realgit" > "$stubs/git"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1   # never the owner's own aliases
"$realgit" init -q "$repo"
echo 'mutation { mergePullRequest(input: {pullRequestId: "x"}) { clientMutationId } }' > "$repo/merge.graphql"
echo '{"query":"mutation { enablePullRequestAutoMerge(input: {pullRequestId: \"x\"}) { clientMutationId } }"}' > "$repo/merge.json"
# the gh stub knows four aliases (a merge, a shell merge, an alias of an alias, a harmless one); the guard reads the
# config file first, so a call without aliases starts no process
mkdir "$repo/gh"; printf 'aliases:\n  mm: pr merge\n' > "$repo/gh/config.yml"; export GH_CONFIG_DIR="$repo/gh"
echo '{"query":"mutation { \u006dergePullRequest(input: {}) { x } }"}' > "$repo/escaped.json"
cat > "$stubs/gh" <<'EOF'
#!/bin/sh
[ "$1 $2" = "alias list" ] && printf 'mm:\tpr merge\nsm:\t!gh pr merge "$1"\nvw:\tpr view\naa:\tmm\n'
exit 0
EOF
# a fake hc: t7h runs a coding agent, t9 a plain shell, anything else is unknown (hc fails)
cat > "$stubs/hc" <<'EOF'
#!/bin/sh
case "$1 $2" in
  "get t7h") echo '{"agent":null,"status":{"app":"claude-code","state":"done"}}' ;;
  "get t9") echo '{"agent":null,"status":null,"foreground":{"name":"bash"}}' ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$stubs/hc"
mkfifo "$repo/pipe.graphql"
while read -r k v; do "$realgit" -C "$repo" config "alias.$k" "$v"; done <<'EOF'
ci commit
br branch
nv commit --no-verify
c2 ci
pf push --force
la lb
lb la
lg log --oneline
sci !git commit --no-verify
sfn !f() { git add -A && git commit "$@"; }; f
st !git status
q1 commit "--no-verify"
q2 commit '-n'
q3 !'git' commit --no-verify
q4 !git-commit --no-verify
q5 !"git" commit -n
q6 commit \-\-no-verify
commit commit --no-verify
whatchanged commit --no-verify
EOF
"$realgit" -C "$repo" config "alias.sub alias.command" "commit --no-verify"
printf '#!/bin/sh\necho "${COMPOSE_PROJECT_NAME:--}" "$@"\n' > "$stubs/docker"; chmod +x "$stubs/docker"
t() { want=$1; shift; PATH="$S:$stubs:$PATH" "$@" >/dev/null 2>&1; rc=$?; got=ok; [ $rc -eq 126 ] && got=blocked; [ "$got" = "$want" ] || { echo "FAIL: $* -> $got (want $want)"; fail=1; }; }
export LONCA_LANE=1 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0="$HOME/lonca/git-hooks"
t blocked env GIT_CONFIG_COUNT=0 git status
t blocked env -u GIT_CONFIG_KEY_0 git status
t blocked env GIT_CONFIG_VALUE_0=fixture git status
t blocked env "GIT_CONFIG_PARAMETERS='core.hooksPath'='/nonexistent'" git push origin x
t blocked env "GIT_CONFIG_PARAMETERS='include.path'='fixture'" git status
t ok      env "GIT_CONFIG_PARAMETERS='user.name'='fixture'" git status
t blocked env -u LONCA_LANE "GIT_CONFIG_PARAMETERS='core.hooksPath'='/nonexistent'" git push origin x
t blocked git commit -m x --no-verify
t blocked git commit --no-veri -m x
t blocked git -C . commit -n -m x
t blocked git commit -anm x
t blocked git merge feature --no-verify
t blocked git push origin x --no-verify
t ok      git commit -m -n
t ok      git commit -uno -m x
t ok      git commit -am "add notes"
t ok      git log -n 3
t ok      git commit -m x -- -n
t ok      git merge --no-verify-signatures feature
t ok      git pull --no-verify-signatures origin x
t blocked git pull --no-verify origin x
t blocked git -c alias.ci=commit ci --no-verify
t blocked git --config-env=alias.ci=FIXTURE ci -m x
t blocked env "GIT_CONFIG_PARAMETERS='alias.ci'='commit --no-verify'" git ci -m x
t blocked git config alias.x "commit --no-verify"
t blocked git config --global alias.x commit
t ok      git config --get alias.x
t blocked git --attr-source HEAD commit --no-verify -m x
t blocked git --attr-source=HEAD commit -n -m x
# aliases already in git config are checked as their expansion
t blocked git -C "$repo" ci --no-verify -m x
t blocked git -C "$repo" ci -n -m x
t ok      git -C "$repo" ci -m x
t blocked git -C "$repo" br -D x
t ok      git -C "$repo" br -d x
t blocked git -C "$repo" nv -m x
t blocked git -C "$repo" c2 -an -m x
t blocked git -C "$repo" pf origin x
t blocked git -C "$repo" la
t ok      git -C "$repo" lg -n 3
t blocked git -C "$repo" sci -m x
t blocked git -C "$repo" sfn -n -m x
t ok      git -C "$repo" sfn -m x
t ok      git -C "$repo" st --short
t blocked git -C "$repo" "sub alias" -m x
t blocked git -C "$repo" q1 -m x
t blocked git -C "$repo" q2 -m x
t blocked git -C "$repo" q3 -m x
t blocked git -C "$repo" q4 -m x
t blocked git -C "$repo" q5 -m x
t blocked git -C "$repo" q6 -m x
t ok      git -C "$repo" commit -m x
t blocked git -C "$repo" whatchanged
# gh shim: the argv decides. Every real merge spelling is denied; text that only says "merge" passes.
t blocked gh pr merge 3 --squash
t blocked gh pr -R a/b merge 3
t blocked gh pr merge -R a/b 3
t blocked gh --repo a/b pr merge 3
t blocked gh --author-email a@b pr merge 1
t blocked gh pr --author-email a --author-email b merge 1
t blocked gh --unknown-flag x pr --other y merge 1
t blocked gh api --unknown x repos/a/b/pulls/3/merge -X PUT
t blocked gh api graphql -F query=@"$repo/pipe.graphql"
t blocked gh -R a/b pr merge 3
t blocked gh api repos/a/b/pulls/3/merge -X PUT
t blocked gh api /repos/a/b/pulls/3/merge
t blocked gh api repos/{owner}/{repo}/pulls/3/merge -X PUT
t blocked gh -X PUT api repos/a/b/pulls/3/merge
t blocked gh --method PUT api repos/a/b/pulls/3/merge
t blocked gh api --method=PUT repos/a/b/pulls/3/merge
t blocked gh api https://api.github.com/repos/a/b/pulls/3/merge -X PUT
t blocked gh api 'repos/a/b/pulls/3/merge#x' -X PUT
t blocked gh api 'repos/a/b/pulls/3/merge?x=1' -X PUT
t blocked gh api repos/a/b/pulls/3/merge/ -X PUT
t blocked gh api repos/a/b/pulls/3%2Fmerge -X PUT
t blocked gh api repos/a/b/merges -f base=main -f head=x
t blocked gh api graphql -f 'query=mutation { mergePullRequest(input: {pullRequestId: "x"}) { clientMutationId } }'
t blocked gh api graphql -f 'query=mutation{enablePullRequestAutoMerge(input:{pullRequestId:"x"}){clientMutationId}}'
t blocked gh api graphql -f 'query=mutation{mergeBranch(input:{}){clientMutationId}}'
t blocked gh api graphql -f 'query=mutation{enqueuePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql -F 'query=mutation{mergePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql --field 'query=mutation{mergePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql --raw-field 'query=mutation{mergePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql '--raw-field=query=mutation{mergePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql '--field=query=mutation{mergePullRequest(input:{}){clientMutationId}}'
t blocked gh api graphql -f 'query=mutation { #"""
mergePullRequest(input:{}) { clientMutationId } #"""
}'
t blocked gh api graphql -f 'query=mutation{ MERGEPULLREQUEST(input:{}){x} }'
t blocked gh api graphql -F query=@"$repo/merge.graphql"
t blocked gh api graphql -F query=@-
t blocked gh api graphql --input "$repo/merge.json"
t blocked gh api graphql --input="$repo/merge.json"
t blocked gh api graphql --input "$repo/escaped.json"
t blocked gh api graphql --input -
t blocked gh api graphql --input=/dev/stdin
t blocked gh api graphql --input /proc/self/fd/0
t blocked gh api graphql -F query=@/dev/stdin
t blocked gh api graphql --input "$repo/missing.json"
t blocked gh mm 3
mkdir "$repo/gh2"; printf 'aliases: {mm: pr merge}\n' > "$repo/gh2/config.yml"
t blocked env GH_CONFIG_DIR="$repo/gh2" gh mm 3
t blocked gh sm 3
t blocked gh aa 3
t ok      gh vw 3
t ok      gh api repos/a/b/pulls/3/comments/5/replies -f body="merge rows by id"
t ok      gh api repos/a/b/pulls/3/comments -f body="then gh pr merge 3 and repos/a/b/pulls/3/merge"
t ok      gh api repos/a/b/pulls/3/comments/5/replies --input -
t ok      gh api graphql -f 'query=query { viewer { login } }'
t ok      gh api repos/a/b/pulls/3/merge-notes
t ok      gh pr comment 3 --body "run gh pr merge later"
t ok      gh pr comment 3 --body "gh pr merge (later); ok"
t ok      gh pr view 3 --json mergeable
# accepted false positives of the token rule: the word `merge` after `pr` (a search, a branch named merge)
t blocked gh pr list --search merge
t blocked gh pr comment 3 -b merge
t ok      gh --version
t blocked git push --force origin x
t blocked git push origin x --force
t blocked git reset --hard
t blocked git clean -fdx
t blocked git branch -D x
t blocked git push origin +x
t blocked git push origin main
t blocked git push origin HEAD:main
t blocked git push -u origin master
t blocked git push origin --delete x
t blocked git push origin :x
t blocked git -c core.hooksPath=/dev/null push origin x
t blocked git -C . config --local --unset core.hooksPath
t blocked git config --unset-all core.hookspath
t ok      git config --local --get core.hooksPath
t ok      git --version
t ok      git status --short
t blocked git config --local core.hooksPath "$HOME/lonca/git-hooks"
t blocked git config --local --remove-section core
t blocked git config rename-section core other
t blocked git config remove-section CORE
t blocked git config --local -e
t blocked git config edit
t blocked git config --edit
t blocked git config --local include.path fixture
t blocked git config set includeIf.gitdir:fixture.path fixture
t ok      git config --get include.path
# message text, -c values and paths never trip a rule; the subcommand and its own options do
t ok      git commit --dry-run -m "clean up X"
t ok      git commit -m "fix: push to main later"
t ok      git commit -m "reset --hard" -m "push origin main"
t ok      git commit --message "--no-verify"
t ok      git commit -m -D --author "push -f <a@b>"
t ok      git commit -F clean
t ok      git tag -a v1 -m "git clean and branch -D"
t ok      git tag -m "push origin +main" v1
t ok      git notes add -m "reset --hard; --no-verify" HEAD
t ok      git merge -m "--no-verify" feature
t ok      git commit -m "alias.x=1 core.hooksPath=/dev/null"
t ok      git -c user.name="git clean main" commit -m x
t ok      git config user.name "push origin main"
t ok      git log -- clean
t ok      git checkout main
t ok      git status clean
t ok      git push origin x -o "main"
t blocked git clean
t blocked git -C . clean -n
t blocked git push origin x:main
t blocked git push origin refs/heads/x:refs/heads/main
t blocked git push origin -- main
t blocked git push -- origin +x
t blocked git push -uf origin x
t blocked git push --force-with-lease origin x
t blocked git push -d origin x
t blocked git branch -Dq x
t blocked git -c alias.x=y status
t blocked git --config-env alias.x=FIXTURE status
t blocked lonca migrate
t blocked lonca init fixture
t blocked lonca remove fixture
t blocked lonca questions answer Q-1 fixture
t blocked lonca questions drop Q-1 fixture
t blocked pkill -f nothing-xyz
# the PreToolUse hook reads the whole shell command as text: a command that names gh and a merge is denied, unless it
# is a pure message (hc send) or one plain gh call whose parsed argv is no merge
m() { want=$1; printf '%s' "$2" | PATH="$S:$stubs:$PATH" python3 -I "$S/merge-check.py" --command; rc=$?; got=ok; [ $rc -eq 1 ] && got=blocked; [ "$got" = "$want" ] || { echo "FAIL: $2 -> $got (want $want)"; fail=1; }; }
m blocked 'gh pr merge 3 --squash'
m blocked 'cd x && gh pr merge 3'
m blocked 'FOO=1 /usr/bin/gh pr merge 3'
m blocked '/home/u/.local/share/mise/shims/gh pr merge 3'
m blocked 'echo go; env -i gh pr merge 3'
m blocked 'timeout 60 /usr/bin/gh pr merge 3'
m blocked 'nice -n 5 /usr/bin/gh pr merge 3'
m blocked 'env -u FOO /usr/bin/gh pr merge 3'
m blocked 'xargs -n 1 /usr/bin/gh pr merge'
m blocked 'sudo -u root gh pr merge 3'
m blocked 'gh --author-email a@b pr merge 1'
m blocked '/usr/bin/gh pr --author-email a --author-email b merge 1'
m blocked 'hc send t9 "gh pr merge 1"'
m blocked 'hc send t9 "/usr/bin/gh -R o/r pr merge 1"'
m blocked 'hc send nobody "gh pr merge 1"'
m blocked 'hc send --force t9 "gh pr merge 1"'
m blocked 'hc send t7h hi # <<EOF
/usr/bin/gh -R o/r pr merge 1
EOF'
m blocked 'hc send t7h a\<<EOF
/usr/bin/gh -R o/r pr merge 1
EOF'
m ok 'hc send t7h "do not run gh pr merge (it is blocked)"'
m ok 'hc send t7h "gh pr merge; wait | then & go"'
m ok 'gh pr comment 3 --body "gh pr merge (later); ok"'
m blocked 'cat m.json | gh api graphql --input -'
m blocked 'gh api graphql --input - < m.json'
m blocked 'gh api graphql --field=query="mutation{mergePullRequest(input:{}){x}}"'
m blocked 'sudo -u dizer /usr/bin/gh pr merge 3'
m blocked 'exec -a x /usr/bin/gh pr merge 3'
m blocked 'time -p /usr/bin/gh pr merge 3'
m blocked '{ /usr/bin/gh pr merge 3; }'
m blocked '! /usr/bin/gh pr merge 3'
m blocked 'if true; then /usr/bin/gh pr merge 3; fi'
m blocked 'for i in 3; do /usr/bin/gh pr merge $i; done'
m blocked 'echo "$(cd x; (/usr/bin/gh pr merge 3))"'
m blocked 'bash -c "gh pr merge 3"'
m blocked "bash -c 'gh pr merge 3"
m blocked 'eval "gh pr merge 3"'
m blocked 'x=$(gh pr merge 3)'
m blocked 'echo "$(gh pr merge 3)"'
m blocked 'echo ` gh pr merge 3'
m blocked "echo 'gh pr merge 3' | sh"
m blocked "printf 'gh pr merge 3' | bash"
m blocked "sh <<'EOF'
gh pr merge 3
EOF"
m blocked "bash <<EOF
/usr/bin/gh pr merge 3
EOF"
m blocked "sh <<< 'gh pr merge 3'"
m blocked "bash <(echo 'gh pr merge 3')"
m blocked 'echo "<<EOF"
/usr/bin/gh pr merge 3
EOF'
m blocked "gh pr comment 3 --body '<<EOF'
gh pr merge 3
EOF"
m blocked "python3 -c \"import os; os.system('gh pr merge 3')\""
m blocked 'g=/usr/bin/gh; $g pr merge 3'
m blocked 'gh \
pr merge 3'
m blocked 'gh -R a/b pr merge 3'
m blocked 'gh api repos/a/b/pulls/3/merge -X PUT'
m blocked 'gh api https://api.github.com/repos/a/b/pulls/3/merge -X PUT'
m blocked 'gh api repos/a/b/merges -f base=main -f head=x'
m blocked 'gh api graphql -f query="mutation{mergePullRequest(input:{pullRequestId:1}){clientMutationId}}"'
m blocked "gh api graphql -F query=@- <<'EOF'
mutation{mergePullRequest(input:{pullRequestId:1}){clientMutationId}}
EOF"
m blocked "gh api graphql --input - <<'EOF'
{\"query\":\"mutation{mergePullRequest(input:{pullRequestId:1}){clientMutationId}}\"}
EOF"
m blocked "echo 'mutation{mergeBranch(input:{}){x}}' | gh api graphql -F query=@-"
m blocked 'gh pr comment 3 --body ok && gh pr merge 3'
m blocked 'gh pr comment 3 --body "$(gh pr merge 3)"'
m ok 'hc send t7h "do not run gh pr merge 3 or gh api repos/a/b/pulls/3/merge"'
m ok 'hc send t7h "mergePullRequest and /usr/bin/gh pr merge are denied"'
m blocked 'hc send t7h "$(gh pr merge 3)"'
m blocked 'hc send t7h "x"; gh pr merge 3'
m ok 'gh pr comment 3 --body "run gh pr merge later"'
m ok 'gh pr comment 3 -b "use /merge in the bot"'
m ok 'gh api repos/a/b/pulls/3/comments/5/replies -f body="merge rows by id"'
m ok 'gh api repos/a/b/pulls/3/comments/5/replies -f body="gh pr merge and repos/a/b/pulls/3/merge"'
m ok 'gh issue comment 5 -b "gh pr merge 5 is blocked"'
m ok "gh pr comment 3 --body-file - <<'EOF'
gh pr merge 3
mergePullRequest
EOF"
m ok "gh api repos/a/b/pulls/3/comments/5/replies --input - <<'EOF'
{\"body\":\"merge rows by id\"}
EOF
git status"
m ok 'git merge origin/main'
m ok 'git commit -m "revert: merge step"; gh pr view 3'
m ok 'grep -rn mergeBranch src'
m ok 'gh pr view 3 --json mergeable'
m ok 'gh pr view 3'
m ok 'echo "gh is fine"; git status'
m blocked 'git commit -m "gh pr merge"; gh pr view 3'
m blocked 'echo "gh pr merge 3"'
# cost stays small: a large command is refused, an unterminated here-doc opener per line stays linear
m blocked "$(python3 -c 'print("x " * 60000)')"
m blocked "$(python3 -c 'print("cat <<X\ngh pr merge 3\n" * 3000)')"
# docker in a lane: run/create get the lane's label, compose gets the lane as its project; outside lanes nothing changes
d() { want=$1; shift; got=$(PATH="$S:$stubs:$PATH" "$@" 2>&1); [ "$got" = "$want" ] || { echo "FAIL: $* -> '$got' (want '$want')"; fail=1; }; }
d "- run --label lonca.lane=ml-x --rm -e A=1 busybox true" env LONCA_LANE=ml-x docker run --rm -e A=1 busybox true
d "- --context c container create --label lonca.lane=ml-x busybox" env LONCA_LANE=ml-x docker --context c container create busybox
d "- -H unix:///x run --label lonca.lane=ml-x busybox run" env LONCA_LANE=ml-x docker -H unix:///x run busybox run
d "- ps -a --filter name=run" env LONCA_LANE=ml-x docker ps -a --filter name=run
d "lonca-lane-ml-x compose up -d" env LONCA_LANE=ml-x docker compose up -d
d "mine compose up -d" env LONCA_LANE=ml-x COMPOSE_PROJECT_NAME=mine docker compose up -d
d "- run busybox" env LONCA_LANE=1 docker run busybox
d "- run busybox" env -u LONCA_LANE docker run busybox
d "- compose up" env -u LONCA_LANE docker compose up
[ $fail -eq 0 ] && echo "all shim cases pass"; exit $fail
