#!/bin/sh
# Invoked by shims/check.sh with the resolved directory.
S=$1; fail=0
# In a lane's scope every case would be that lane's own, whatever name it sets: run them in another scope.
! grep -q '/lonca-lane-' /proc/self/cgroup 2>/dev/null || exec systemd-run --user --scope --quiet --collect --unit="lonca-test-$$" sh "$0" "$@"
exec </dev/null   # a case that reads stdin gets a file of its own
# A regression should fail the test without forwarding a mutating test case to a real CLI.
stubs=$(mktemp -d) repo=$(mktemp -d)
trap 'rm -f "$stubs/pkill" "$stubs/hc" "$stubs/docker" && rmdir "$stubs"; rm -rf "$repo"' EXIT
ln -s "$S" "$repo/shim link"
ln -s 'shim link/hc' "$repo/hc"
ln -s cycle "$repo/cycle"
[ "$("$S/guard" --realpath "$repo/hc")" = "$S/guard" ] &&
  ! "$S/guard" --realpath "$repo/cycle" || { echo "FAIL: shim path resolution"; fail=1; }
for n in pkill hc; do
  echo '#!/bin/sh' > "$stubs/$n"
  echo 'exit 0' >> "$stubs/$n"
  chmod +x "$stubs/$n"
done
cat > "$stubs/docker" <<'STUB'
#!/bin/sh
case " $* " in *" context show ") echo "${STUBCTX:-default}"; exit 0 ;; esac
case " $* " in *" config "*) [ -z "$STUBFAIL" ] || exit 1; printf '{\n  "name": "%s",\n  "x": 1\n}\n' "${STUBNAME:-$(basename "$PWD" | tr A-Z a-z | tr -cd 'a-z0-9_-' | sed 's/^[-_]*//')}"; exit 0 ;; esac
echo "${COMPOSE_PROJECT_NAME:--}" "$@"
STUB
chmod +x "$stubs/docker"
t() { want=$1; shift; PATH="$S:$stubs:$PATH" "$@" >/dev/null 2>&1; rc=$?; got=ok; [ $rc -eq 126 ] && got=blocked; [ "$got" = "$want" ] || { echo "FAIL: $* -> $got (want $want)"; fail=1; }; }
# What a lead may do can only be tried outside a lane: a lane's command stays the lane's, also without LONCA_LANE.
lead() { [ "$own" = none ] || return 0; "$@"; }
own=$(python3 -I "${S%/*}/bin/lonca_registry.py" --own-lane | sed -n 1p)
[ "$own" = none ] || echo "in a lane: the cases of a lead's shell are skipped" >&2
t blocked env LONCA_LANE=ml-x lane --approve other
t ok env LONCA_LANE=ml-x lane --help
t blocked lonca migrate
t blocked lonca init fixture
t blocked lonca remove fixture
t blocked lonca cleanup-merged fixture
t blocked lonca prune-plugins
t blocked lonca questions answer Q-1 fixture
t blocked lonca questions drop Q-1 fixture
t blocked lonca tasks add fixture
t blocked lonca tasks set 1 done
t blocked pkill -f nothing-xyz
# hc send --force is refused in a lane only
t blocked env LONCA_LANE=ml-x hc send t1 hi --force
t blocked env LONCA_LANE=ml-x hc send --force t1 hi
t blocked env LONCA_LANE=ml-x hc --json send t1 hi --force
t blocked env LONCA_LANE=ml-x hc send --if idle t1 hi --force
t ok env LONCA_LANE=ml-x hc send --if idle t1 hi
PATH="$repo/shim link:$stubs:$PATH" hc send t1 hi || { echo "FAIL: forwarding through a shim directory symlink"; fail=1; }
PATH="$repo:$stubs:$PATH" hc send t1 hi || { echo "FAIL: forwarding through an external shim symlink"; fail=1; }
t ok env LONCA_LANE=ml-x hc send t1 'text with --force inside'
t ok env LONCA_LANE=ml-x hc send t1 -- --force
t blocked env LONCA_LANE=ml-x hc --session s send t1 hi --force
t blocked env LONCA_LANE=ml-x hc --session=s send --force t1 hi
t ok env LONCA_LANE=ml-x hc --session s send t1 hi
t ok env LONCA_LANE=ml-x hc send t1 hi
t ok env LONCA_LANE=ml-x hc ls --force
lead t ok env -u LONCA_LANE hc send --force t1 hi
# a lane never types into its own terminal
t blocked env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc keys t9 1
t blocked env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc keys ml-x enter
t blocked env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc --json keys box/t9 1
t blocked env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc send t9 hi
t blocked env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc send --if idle ml-x hi
t ok env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc keys t8 1
t ok env LONCA_LANE=ml-x HC_TERMINAL_ID=t9 hc send t8 ml-x
lead t ok env -u LONCA_LANE HC_TERMINAL_ID=t9 hc keys t9 1
t blocked env LONCA_LANE=ml-x hc connect
t blocked env LONCA_LANE=ml-x hc label t9 a=b
t blocked env LONCA_LANE=ml-x hc --json label ml-x lonca.run=x
t blocked env LONCA_LANE=ml-x hc --session s connect
t ok env LONCA_LANE=ml-x hc send t8 label
lead t ok env -u LONCA_LANE hc label t9 a=b
# a command of the lane that dropped the variable
in_lane() { want=$1; shift; PATH="$S:$stubs:$PATH" LONCA_LANE=ml-x HC_TERMINAL_ID=t9 sh -c 'env -u LONCA_LANE -u HC_TERMINAL_ID "$@"; exit $?' sh "$@" >/dev/null 2>&1; rc=$?; got=ok; [ $rc -eq 126 ] && got=blocked; [ "$got" = "$want" ] || { echo "FAIL: dropped LONCA_LANE: $* -> $got (want $want)"; fail=1; }; }
if [ -d /proc/self ]; then
  in_lane blocked hc send --force t1 hi
  in_lane blocked hc keys t9 1
  in_lane blocked hc label t9 a=b
  in_lane blocked lane --approve other
  in_lane ok hc send t1 hi
fi
# docker in a lane: run/create get the lane's label, compose gets the lane as its project; outside lanes nothing changes
unset LONCA_LANE_ID COMPOSE_PROJECT_NAME
d() { want=$1; shift; got=$(PATH="$S:$stubs:$PATH" "$@" 2>&1); [ "$got" = "$want" ] || { echo "FAIL: $* -> '$got' (want '$want')"; fail=1; }; }
d "- run --label lonca.lane.id=0123456789abcdef0123456789abcdef --rm -e A=1 busybox true" env LONCA_LANE=ml-x LONCA_LANE_ID=0123456789abcdef0123456789abcdef docker run --rm -e A=1 busybox true
d "- --context c container create --label lonca.lane.id=0123456789abcdef0123456789abcdef busybox" env LONCA_LANE=ml-x LONCA_LANE_ID=0123456789abcdef0123456789abcdef docker --context c container create busybox
d "- -H unix:///x run --label lonca.lane.id=0123456789abcdef0123456789abcdef busybox run" env LONCA_LANE=ml-x LONCA_LANE_ID=0123456789abcdef0123456789abcdef docker -H unix:///x run busybox run
d "- ps -a --filter name=run" env LONCA_LANE=ml-x docker ps -a --filter name=run
d "lonca-run-0123456789abcdef0123456789abcdef compose up -d" env LONCA_LANE=ml-x LONCA_LANE_ID=0123456789abcdef0123456789abcdef docker compose up -d
# a lane's own project name stays as it is and is recorded as this run's; names that are the default are not
rec="$repo/home/.local/state/lonca/compose-projects"
p() { rm -rf "$repo/home"; want=$1 file=$2; shift 2; got=$(PATH="$S:$stubs:$PATH" HOME="$repo/home" LONCA_LANE=ml-x LONCA_LANE_ID=0123456789abcdef0123456789abcdef "$@" 2>&1)
  [ "$got" = "$want" ] && { if [ -z "$file" ]; then [ -z "$(ls -A "$rec" 2>/dev/null)" ]; else [ -e "$rec/$file" ]; fi; } || { echo "FAIL: $* -> '$got' (want '$want', record '$file')"; fail=1; }; }
p "- compose -p x up -d" x@0123456789abcdef0123456789abcdef docker compose -p x up -d
p "- compose -p=x up" x@0123456789abcdef0123456789abcdef docker compose -p=x up
p "- compose -px up" x@0123456789abcdef0123456789abcdef docker compose -px up
p "- compose --project-name x up" x@0123456789abcdef0123456789abcdef docker compose --project-name x up
p "- compose --project-name=x up" x@0123456789abcdef0123456789abcdef docker compose --project-name=x up
p "- --context c compose -f a.yml -p x up -p 80:80" x@0123456789abcdef0123456789abcdef docker --context c compose -f a.yml -p x up -p 80:80
p "- compose -f a.yml -p x up -p 80:80" x@0123456789abcdef0123456789abcdef docker compose -f a.yml -p x up -p 80:80
p "mine compose up -d" mine@0123456789abcdef0123456789abcdef env COMPOSE_PROJECT_NAME=mine docker compose up -d
p "lonca-run-0123456789abcdef0123456789abcdef compose up -d" "" env COMPOSE_PROJECT_NAME=lonca-run-0123456789abcdef0123456789abcdef docker compose up -d
p "- compose up -d" fromfile@0123456789abcdef0123456789abcdef env STUBNAME=fromfile docker compose up -d
ID=0123456789abcdef0123456789abcdef
# only create-type subcommands record; an own, non-file name is never taken for a default; a file's name is found again for ps
p "- compose --file=a.yml --env-file e --project-directory /tmp -p x up -d" x@$ID docker compose --file=a.yml --env-file e --project-directory /tmp -p x up -d
p "- -H unix:///x compose -p x up" x@$ID docker -H unix:///x compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "-H	unix:///x" ] || { echo "FAIL: -H not recorded as the target"; fail=1; }
p "- compose -p x up" x@$ID env DOCKER_HOST=unix:///x docker compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "-H	unix:///x" ] || { echo "FAIL: DOCKER_HOST not recorded as the target"; fail=1; }
p "- compose -f a.yml -f b.yml --profile p -p x up" x@$ID docker compose -f a.yml -f b.yml --profile p -p x up
d "lonca-lane-ml-x compose up" env LONCA_LANE=ml-x LONCA_LANE_ID=not-a-valid-id docker compose up
p "- --context=c compose -p x up" x@$ID docker --context=c compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--context	c" ] || { echo "FAIL: --context= not recorded as the target"; fail=1; }
p "- -c c compose -p x up" x@$ID docker -c c compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--context	c" ] || { echo "FAIL: -c not recorded as the target"; fail=1; }
p "- compose -p x up" x@$ID env STUBCTX=other docker compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--context	other" ] || { echo "FAIL: the current context is not recorded as the target"; fail=1; }
p "- compose -p x up" x@$ID env DOCKER_CONTEXT=c docker compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--context	c" ] || { echo "FAIL: DOCKER_CONTEXT not recorded as the target"; fail=1; }
p "- compose --project-directory /tmp up" fromfile@$ID env STUBNAME=fromfile docker compose --project-directory /tmp up
got=$(PATH="$S:$stubs:$PATH" HOME="$repo/home" LONCA_LANE=ml-x LONCA_LANE_ID=$ID docker compose --project-directory /tmp ps 2>&1)
[ "$got" = "fromfile compose --project-directory /tmp ps" ] || { echo "FAIL: a file's name from a project directory is found again: '$got'"; fail=1; }
# a bare ps after `-p x up` in the same folder resolves to the newest record of that folder
p "- compose -p older up" older@$ID docker compose -p older up
PATH="$S:$stubs:$PATH" HOME="$repo/home" LONCA_LANE=ml-x LONCA_LANE_ID=$ID docker compose -p newer up >/dev/null 2>&1
got=$(PATH="$S:$stubs:$PATH" HOME="$repo/home" LONCA_LANE=ml-x LONCA_LANE_ID=$ID docker compose ps 2>&1)
[ "$got" = "newer compose ps" ] || { echo "FAIL: bare ps does not resolve to the newest record: '$got'"; fail=1; }
p "- compose -p x up" x@$ID env DOCKER_CONTEXT=c DOCKER_HOST=unix:///x docker compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--context	c" ] || { echo "FAIL: DOCKER_CONTEXT must beat DOCKER_HOST"; fail=1; }
p "- compose -p x up" x@$ID env DOCKER_CONFIG=/cfg docker compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--config	/cfg	--context	default" ] || { echo "FAIL: DOCKER_CONFIG not recorded"; fail=1; }
p "- --config /c2 compose -p x up" x@$ID docker --config /c2 compose -p x up
[ "$(sed -n 5p "$rec/x@$ID")" = "--config	/c2	--context	default" ] || { echo "FAIL: --config not recorded"; fail=1; }
# a default-named stack on a daemon that is not the default one: the daemon is noted for cleanup, no project record
p "lonca-run-$ID compose up -d" "" env STUBCTX=other docker compose up -d
[ "$(cat "$repo"/home/.local/state/lonca/compose-targets/$ID.*)" = "--context	other" ] || { echo "FAIL: daemon of a default-named stack not noted"; fail=1; }
p "lonca-run-$ID compose up -d" "" docker compose up -d
[ ! -e "$repo/home/.local/state/lonca/compose-targets" ] || { echo "FAIL: a default daemon is noted"; fail=1; }
p "- compose -p x ps" "" docker compose -p x ps
p "- compose -p x logs" "" docker compose -p x logs
p "lonca-run-$ID compose ps" "" docker compose ps
p "- compose up -d" fromfile@$ID env STUBNAME=fromfile docker compose up -d
got=$(PATH="$S:$stubs:$PATH" HOME="$repo/home" LONCA_LANE=ml-x LONCA_LANE_ID=$ID docker compose ps 2>&1)
[ "$got" = "fromfile compose ps" ] || { echo "FAIL: a file's project name is not found again for ps: '$got'"; fail=1; }
sed -n 1,4p "$rec/fromfile@$ID" | tail -2 | tr '\n' ' ' | grep -q '^1 [0-9]* $' || { echo "FAIL: record has no flag and time"; fail=1; }
p "- compose up -d" "" env STUBFAIL=1 docker compose up -d   # config failed: nothing exported, nothing recorded
p "- run --label lonca.lane.id=$ID busybox" "" docker run busybox
d "- run --label lonca.lane=ml-x busybox" env LONCA_LANE=ml-x docker run busybox
d "lonca-lane-ml-x compose up -d" env LONCA_LANE=ml-x docker compose up -d
d "- run busybox" env LONCA_LANE=1 docker run busybox
lead d "- run busybox" env -u LONCA_LANE docker run busybox
lead d "- compose up" env -u LONCA_LANE docker compose up
# pgrep -f never lists the shell that runs it (its command line holds the pattern), finds other processes, and otherwise
# behaves like the real one: exit codes, -c, -d, -n, -o, and a flag-looking word inside the pattern
sh -c 'sleep 30; : zzm-other' & o1=$!
sh -c 'sleep 30; : zzm-other' & o2=$!
sleep 1
d "$o1
$o2" sh -c "$S/pgrep -f zzm-other 2>/dev/null"
d "" sh -c "$S/pgrep -f 'zzm-other -c y' 2>/dev/null; true"        # -c inside a pattern is not the flag
d "2" sh -c "$S/pgrep -f '(' >/dev/null 2>&1; echo \$?"            # the real pgrep's error code
d "1" sh -c "$S/pgrep -f zzm-nobody >/dev/null 2>&1; echo \$?"
d "$o1,$o2" sh -c "$S/pgrep -d, -f zzm-other 2>/dev/null"
d "$o1,$o2" sh -c "$S/pgrep -fd, zzm-other 2>/dev/null"
d "2" sh -c "$S/pgrep -c -f zzm-other 2>/dev/null"
d "$o2" sh -c "$S/pgrep -n -f zzm-other 2>/dev/null"                # the caller is the newest, but not a candidate
d "$o1" sh -c "$S/pgrep -o -f zzm-other 2>/dev/null"
# Give both commands the same matching ancestor. Test the diagnostic whenever the native pgrep includes it.
probe_ancestor() {
  PATH="$(command -p getconf PATH)" sh -c '
    guard=$1 diag=$2 pattern=$3 expected=$4
    shift 4
    native=$(pgrep "$@" -f "$pattern")
    [ "$?" -le 1 ] || exit 1
    seen=excludes
    printf "%s\n" "$native" | grep -Fxq "$$" && seen=includes
    printf "native pgrep %s %s its matching ancestor\n" "${1:-default}" "$seen"
    [ "$seen" = "$expected" ] || exit 1
    filtered=$("$guard" "$@" -f "$pattern" 2>"$diag")
    [ "$?" -eq 1 ] && [ -z "$filtered" ] || exit 1
    count=$("$guard" "$@" -c -f "$pattern" 2>/dev/null)
    [ "$?" -eq 1 ] && [ "$count" = 0 ] || exit 1
    if [ "$seen" = includes ]; then
      grep -q "left out" "$diag"
    else
      [ ! -s "$diag" ]
    fi
  ' sh "$S/pgrep" "$repo/pgrep.stderr" "lonca-pgrep-${repo##*/}" "$@"
}
if [ "$(uname -s)" = Darwin ]; then
  probe_ancestor excludes && probe_ancestor includes -a || fail=1
else
  probe_ancestor includes || fail=1
fi
kill $o1 $o2
[ $fail -eq 0 ] && echo "all shim cases pass"; exit $fail
