#!/bin/sh
# Self-check: sh ~/lonca/shims/check.sh
S=$(dirname "$(readlink -f "$0")"); fail=0
exec </dev/null   # a case that reads stdin gets a file of its own
# A regression should fail the test without forwarding a mutating test case to a real CLI.
stubs=$(mktemp -d) repo=$(mktemp -d)
trap 'rm -f "$stubs/git" "$stubs/gh" "$stubs/pkill" "$stubs/docker" && rmdir "$stubs"; rm -rf "$repo"' EXIT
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
echo '{"query":"{ viewer { login } }"}' > "$repo/plain.txt"
echo 'mutation { mergePullRequest(input: {pullRequestId: "x"}) { clientMutationId } }' > "$repo/merge.graphql"
echo '{"query":"mutation { enablePullRequestAutoMerge(input: {pullRequestId: \"x\"}) { clientMutationId } }"}' > "$repo/merge.json"
# the gh stub knows four aliases (a merge, a shell merge, an alias of an alias, a harmless one); the guard reads the
# config file first, so a call without aliases starts no process
mkdir "$repo/gh"; printf 'aliases:\n  mm: pr merge\n' > "$repo/gh/config.yml"; export GH_CONFIG_DIR="$repo/gh"
echo '{"query":"mutation { \u006dergePullRequest(input: {}) { x } }"}' > "$repo/escaped.json"
# gh prints these exactly so (quoted when YAML needs it); the stub replays them
cat > "$repo/aliases.txt" <<'EOF'
mm: pr merge
sm: '!gh pr merge "$1"'
vw: pr view
aa: mm
a2: api repos/{owner}/{repo}/pulls/$1/merge -X PUT
q: pr list --search "a b"
sg: '!gh api graphql -f query=''mutation{mergePullRequest(input:{}){x}}'''
co2: pr checkout 'x y'
cm: pr comment 1
EOF
# STUB_ALIAS_FAIL: `alias list` fails; STUB_ALIAS_LOG: lists its calls; STUB_STDIN_OUT: keeps the stdin gh received
printf '#!/bin/sh\nif [ "$1 $2" = "alias list" ]; then [ -z "$STUB_ALIAS_LOG" ] || echo x >> "$STUB_ALIAS_LOG"; [ -z "$STUB_ALIAS_FAIL" ] || exit 1; cat "%s/aliases.txt"; exit 0; fi\n[ -z "$STUB_STDIN_OUT" ] || cat > "$STUB_STDIN_OUT"\nexit 0\n' "$repo" > "$stubs/gh"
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
t blocked gh api graphql -F query=@- <"$repo/merge.graphql"
t ok      gh api graphql -F query=@- <"$repo/plain.txt"
t blocked gh api graphql --input "$repo/merge.json"
t blocked gh api graphql --input="$repo/merge.json"
t blocked gh api graphql --input "$repo/escaped.json"
t blocked gh api graphql --input - <"$repo/merge.json"
t ok      gh api graphql --input - <"$repo/plain.txt"
t blocked gh api graphql --input=/dev/stdin
t blocked gh api graphql --input /proc/self/fd/0
t blocked gh api graphql -F query=@/dev/stdin
t blocked gh api graphql --input "$repo/missing.json"
t blocked gh mm 3
mkdir "$repo/gh2"; printf 'aliases: {mm: pr merge}\n' > "$repo/gh2/config.yml"
t blocked env GH_CONFIG_DIR="$repo/gh2" gh mm 3
t blocked gh sm 3
t blocked gh aa 3
t blocked gh a2 3
t blocked gh sg
t blocked gh pr view 3 mm
t blocked gh --unknown x mm 3
t ok      gh co2
t ok      gh vw 3
t ok      gh q
t ok      gh api repos/a/b/pulls/3/comments/5/replies -f body="merge rows by id"
t ok      gh api repos/a/b/pulls/3/comments -f body="then gh pr merge 3 and repos/a/b/pulls/3/merge"
t ok      gh api repos/a/b/pulls/3/comments/5/replies --input - </dev/null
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
# ai-trace-gh: the exact argv of each spelling, a trace in the text (blocked) and look-alikes (ok); a file's contents count
printf 'Generated with Claude Code\n' > "$repo/trace.md"; printf 'please merge this\n' > "$repo/clean.md"; printf '## %s\n' "Generated with Claude Code" > "$repo/heading.md"
printf '{"body":"Generated with Claude Code"}' > "$repo/trace.json"; printf 'query=Generated with Claude Code\n' > "$repo/q.txt"
tr="Generated with Claude Code" T=$S/../bin/ai-trace-gh
a() { want=$1; shift; PATH="$stubs:$PATH" "$T" "$@" >/dev/null 2>&1; rc=$?; got=ok; [ $rc -ne 0 ] && got=blocked; [ "$got" = "$want" ] || { echo "FAIL: gh $* -> $got (want $want)"; fail=1; }; }
a blocked pr comment 1 --body "$tr"
a blocked -R o/r pr edit 3 --body "$tr"
a blocked --repo o/r issue create --title t --body "$tr"
a blocked -R o/r pr edit 3 --body-file "$repo/trace.md"
a blocked pr edit 3 --body-file="$repo/trace.md"
a blocked pr edit 3 -F "$repo/trace.md"
a blocked pr edit 3 "-F$repo/trace.md"
a blocked pr edit 3 -F - 
a blocked pr edit 3 --body-file -
a blocked pr edit 3 --body-file=-
a blocked release create v1 --notes-file "$repo/trace.md"
a blocked pr edit 3 --body-file "$repo/missing.md"
a blocked api repos/o/r/issues/3/comments --input "$repo/trace.json"
a blocked api repos/o/r/issues/3/comments --input -
a blocked api repos/o/r/issues/3/comments --field "body=@$repo/trace.md"
a blocked api repos/o/r/issues/3/comments "-Fbody=@$repo/trace.md"
a blocked api repos/o/r/issues/3/comments -F body=@-
a blocked api repos/o/r/issues/3/comments -f "body=$tr"
a blocked api repos/o/r/issues/3/comments --raw-field "body=$tr"
a blocked api graphql -F "query=@$repo/q.txt"
a blocked cm --body "$tr"
a blocked cm --body-file "$repo/trace.md"
a blocked pr comment 1 --editor
a blocked pr comment 1 -e
a blocked pr comment 1 -eb x
a blocked gist create "$repo/trace.md"
a ok gist create "$repo/clean.md"
a blocked workflow run ci.yml -f "note=$tr"
a ok workflow run ci.yml -f note=fine
a blocked issue create --editor=true
a blocked pr comment 1 --body "## $tr"
a blocked pr comment 1 --body-file "$repo/heading.md"
a ok pr view 3
a ok -R o/r pr view 3 --json body
a ok pr list --search "merge"
a ok pr comment 1 --body "please merge this"
a ok pr comment 1 --body-file "$repo/clean.md"
a ok pr comment 1 -F "$repo/clean.md"
a ok api repos/o/r/issues/3/comments -f "body=merge"
a ok api repos/o/r/issues/3/comments --field "body=@$repo/clean.md"
a ok api user
a ok cm --body "fine"
# stdin body through the shim: read once, checked, and the same bytes reach gh
printf 'line one\n\nit'"'"'s two\n' > "$repo/body.txt"; printf 'line one\n\n%s\n' "$tr" > "$repo/body-trace.txt"
s() { want=$1 f=$2; shift 2; rm -f "$repo/gh-in"; PATH="$S:$stubs:$PATH" STUB_STDIN_OUT="$repo/gh-in" gh "$@" <"$f" >/dev/null 2>&1; rc=$?; got=ok; [ $rc -ne 0 ] && got=blocked
  [ "$got" = "$want" ] || { echo "FAIL: gh $* < $f -> $got (want $want)"; fail=1; }
  [ "$want" = blocked ] || cmp -s "$f" "$repo/gh-in" || { echo "FAIL: gh $* < $f: gh got other bytes"; fail=1; }; }
s ok "$repo/body.txt" pr create --body-file -
s ok "$repo/body.txt" pr edit 3 -F -
s ok "$repo/body.txt" api repos/o/r/issues/3/comments --input -
s ok "$repo/body.txt" api repos/o/r/issues/3/comments -F body=@-
s blocked "$repo/body-trace.txt" pr create --body-file -
s blocked "$repo/body-trace.txt" pr edit 3 -F -
s blocked "$repo/body-trace.txt" api repos/o/r/issues/3/comments --input -
s blocked "$repo/body-trace.txt" api repos/o/r/issues/3/comments -F body=@-
s blocked "$repo/body.txt" pr comment 1 --editor
# alias lookups (ai-trace-gh itself; the merge guard has its own): none for a call that starts with a gh command; a failing lookup refuses with a message, not a traceback
rm -f "$repo/alias.log"; PATH="$stubs:$PATH" STUB_ALIAS_LOG="$repo/alias.log" "$T" pr create --body fine </dev/null >/dev/null 2>&1
[ ! -e "$repo/alias.log" ] || { echo "FAIL: gh pr create ran gh alias list"; fail=1; }
err=$(PATH="$stubs:$PATH" STUB_ALIAS_FAIL=1 "$T" cm --body fine </dev/null 2>&1); rc=$?
{ [ $rc -ne 0 ] && echo "$err" | grep -q "gh alias list" && ! echo "$err" | grep -q Traceback; } || { echo "FAIL: failing alias list -> rc=$rc: $err"; fail=1; }
# the hook: the same calls inside one shell line, a quoted ; or newline, and a trace in a heading
h() { want=$1; got=ok; printf '%s' "$2" | PATH="$S:$stubs:$PATH" python3 -c 'import json,sys;print(json.dumps({"tool_input":{"command":sys.stdin.read()}}))' | PATH="$S:$stubs:$PATH" "$T" --hook >/dev/null 2>&1 || got=blocked
  [ "$got" = "$want" ] || { echo "FAIL: hook '$2' -> $got (want $want)"; fail=1; }; }
h blocked "gh -R o/r pr comment 1 --body 'a; $tr'"
h blocked "echo hi
gh pr comment 1 --body '$tr'"
h blocked "ls && gh pr comment 1 --body '## $tr'"
# a body written earlier in the same line does not exist for the hook: the shim sees it at run time
h ok "cat > $repo/new.md <<'EOF'
fine
EOF
gh pr create --body-file $repo/new.md"
h ok 'f=$(mktemp); echo fine > "$f"; gh pr create --body-file "$f"'
h blocked "cat > $repo/new.md <<'EOF'
$tr
EOF
gh pr create --body-file $repo/new.md"
# heredoc bodies are text: any quote in them, and a line that looks like a gh call, is not a command
h ok "gh pr comment 1 --body-file - <<'EOF'
It's fine
EOF"
h blocked "gh pr comment 1 --body-file - <<'EOF'
It's $tr
EOF"
h ok "cat > $repo/n.md <<'EOF'
gh pr comment 1 --editor
EOF"
h ok "echo it's; gh pr view 1"
h ok "echo it's fine"
h ok "ls # it's"
h ok "cat > $repo/u.md <<'EOF'
user's notes
EOF"
h blocked "gh pr create --body \"\$(cat <<'EOF'
$tr
EOF
)\""
h ok "gh pr view 1 && echo '$tr'"
h ok "gh pr comment 1 --body 'merge; done'"
# commit-msg hook: git's template comments are skipped, "#" lines of a -m or -F message are not
mkdir -p "$repo/home" && ln -sfn "$(cd "$S/.." && pwd)" "$repo/home/lonca"   # the hook runs $HOME/lonca/bin/ai-trace-check: this checkout's
cm_hook() { want=$1; shift; got=ok; printf '%s\n' "$1" > "$repo/msg"; (cd "$repo" && git remote get-url origin >/dev/null 2>&1 || "$realgit" remote add origin x; env -u LONCA_LANE $CMENV HOME="$repo/home" "$S/../git-hooks/commit-msg" "$repo/msg") >/dev/null 2>&1 || got=blocked
  [ "$got" = "$want" ] || { echo "FAIL: commit-msg '$1' -> $got (want $want)"; fail=1; }; }
cm_hook blocked '## Generated with Claude Code'
cm_hook blocked '# Generated with Claude Code'
cm_hook blocked 'x

Co-Authored-By: Claude <noreply@anthropic.com>'
cm_hook ok '## Summary'
cm_hook ok 'fix merge gate

# Please enter the commit message for your changes.
#	modified:   bin/claude-helper'
cm_hook blocked 'x

# Please enter the commit message for your changes.
Co-Authored-By: Claude <noreply@anthropic.com>'
cm_hook blocked 'x

# Please enter the commit message for your changes.
# Co-Authored-By: Claude <noreply@anthropic.com>'
# a NUL byte must not turn the input into "binary" for grep, nor split a phrase
nul() { want=$1; shift; got=ok; "$@" | "$S/../bin/ai-trace-check" >/dev/null 2>&1 || got=blocked
  [ "$got" = "$want" ] || { echo "FAIL: NUL case $* -> $got (want $want)"; fail=1; }; }
nul blocked printf 'x\0\nGenerated with Claude Code\n'
nul blocked printf 'Generated\0 with Claude Code\n'
nul ok printf 'fine\0 text\n'
# round 2: the hook checks the raw text as written; parsing only finds files and stdin
h blocked "gh pr comment 1 --body '$tr' # it's"
h blocked "gh pr comment 1 --body '$tr"
h blocked "echo '<<X'
gh pr comment 1 --body-file $repo/trace.md"
h blocked "echo it's; gh pr comment 1 --body \"$tr\""
# what a call reads but the hook cannot see yet is left to the shim only for a plain `gh` the shim answers
h ok "gh pr create --body-file $repo/missing.md"
h blocked "$stubs/gh pr create --body-file $repo/missing.md"
h blocked "PATH=$stubs:\$PATH gh pr create --body-file $repo/missing.md"
h blocked "env gh pr create --body-file $repo/missing.md"
h blocked "command gh pr create --body-file $repo/missing.md"
h blocked "gh pr create --body-file - < $repo/trace.md"
h blocked "gh pr create --body-file - < $repo/clean.md"
h ok "gh pr create --body-file - <<'EOF'
fine
EOF"
# the hook defers an unreadable body to the shim only when nothing in the command can change what `gh` resolves to
for pre in 'PATH=/usr/bin' 'export PATH=/usr/bin' 'PATH=/usr/bin:$PATH' 'hash -p /bin/true gh' 'alias gh=true' "gh() { :; }" 'function gh { :; }' 'unalias gh' 'cd /tmp' 'source ./x' '. ./x' 'exec env' 'env PATH=/usr/bin true' 'command true' 'builtin true' 'eval true' 'printf -v PATH %s /usr/bin' 'x=`true`' 'echo ${PATH:=/usr/bin}'; do
  h blocked "$pre; printf 'Gen%s' erated > $repo/x; gh pr create --body-file $repo/x"
  h blocked "$pre
printf 'Gen%s' erated > $repo/x
gh pr create --body-file $repo/x"
done
h ok "printf 'fine' > $repo/x; gh pr create --body-file $repo/x"
h ok "mkdir -p $repo/d && printf 'fine' > $repo/d/x 2>&1 && gh pr create --body-file $repo/d/x"
h ok "f=\$(mktemp); gh pr create --body-file \$f"
# a PATH or cd with nothing deferred is no bypass: the hook read every file itself
h ok "PATH=/usr/bin:\$PATH; gh pr create --body-file $repo/clean.md"
h blocked "time gh pr create --body-file $repo/missing.md"
h blocked "sudo gh pr create --body-file $repo/missing.md"
err=$(printf '%s' "time gh pr create --body-file $repo/missing.md" | python3 -c 'import json,sys;print(json.dumps({"tool_input":{"command":sys.stdin.read()}}))' | PATH="$S:$stubs:$PATH" "$T" --hook 2>&1)
echo "$err" | grep -q "time" || { echo "FAIL: time gh message does not say why: $err"; fail=1; }
# heredoc bodies are text for the file scan too; any delimiter word; a marker in a string or comment opens nothing
h ok "cat > $repo/n.md <<'EOF'
gh pr create --body-file $repo/missing.md
EOF
echo done"
h ok "cat > $repo/n.md <<'E-O-F'
gh pr create --body-file $repo/missing.md
E-O-F"
h ok "cat > $repo/n.md <<-'END.1'
	gh pr create --body-file $repo/missing.md
	END.1"
h blocked "cat > $repo/n.md <<'E-O-F'
x
E-O-F
gh pr create --body-file $repo/trace.md"
h blocked "echo \"<<X\"
gh pr create --body-file $repo/trace.md"
h blocked "echo '
<<X
'
gh pr create --body-file $repo/trace.md"
h blocked "ls # <<X
gh pr create --body-file $repo/trace.md"
# one stdin copy for every `-` of a call, a cap on its size, a temp file that never outlives the call
s blocked "$repo/body-trace.txt" api repos/o/r/issues/3/comments --input - -F body=@-
s ok "$repo/body.txt" api repos/o/r/issues/3/comments --input - -F body=@-
head -c 20000000 /dev/zero | tr '\0' x > "$repo/big.txt"
s blocked "$repo/big.txt" pr create --body-file -
err=$(PATH="$S:$stubs:$PATH" gh pr create --body-file - <"$repo/big.txt" 2>&1); echo "$err" | grep -q "16 MB" || { echo "FAIL: 20 MB stdin: $err"; fail=1; }
yes | PATH="$S:$stubs:$PATH" timeout 20 gh pr create --body-file - >/dev/null 2>&1; [ $? -ne 124 ] || { echo "FAIL: yes | gh --body-file - did not end"; fail=1; }
# `=-` is a stdin copy only for the options gh reads a file from: `--label=-` leaves the caller's stdin alone
yes | PATH="$S:$stubs:$PATH" timeout 20 gh pr list --label=- >/dev/null 2>&1; [ $? -eq 0 ] || { echo "FAIL: gh pr list --label=- drained stdin"; fail=1; }
for o in --body-file=- --notes-file=- --input=- -F- -F=- "-Fbody=@-" --field=body=@-; do
  s blocked "$repo/body-trace.txt" pr create "$o"
done
mkdir "$repo/tmp"; mkfifo "$repo/slow"
sleep 5 > "$repo/slow" & writer=$!
PATH="$S:$stubs:$PATH" TMPDIR="$repo/tmp" gh pr create --body-file - < "$repo/slow" >/dev/null 2>&1 & shimpid=$!
sleep 1; kill -TERM $shimpid; wait $shimpid 2>/dev/null
[ -z "$(ls -A "$repo/tmp")" ] || { echo "FAIL: SIGTERM left $(ls "$repo/tmp")"; fail=1; }
kill $writer 2>/dev/null; wait $writer 2>/dev/null
# strict mode and git's editor template: the whole message counts, comment lines too
CMENV="GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=lonca.strictTraces GIT_CONFIG_VALUE_0=true"
cm_hook blocked 'x

# Please enter the commit message for your changes.
#	modified:   bin/claude-helper'
CMENV=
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
