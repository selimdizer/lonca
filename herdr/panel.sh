#!/bin/sh
# The Lonca panel in the Herdr desktop app. Run it on the computer where the app runs, with the app open:
#   panel.sh install [ssh-host]   put it in, or update it: from ~/lonca here, or on that host
#   panel.sh remove               take it out and go back to the layout from before
# The panel runs with your rights, so its files come from origin/main (merged and reviewed), never from a working tree.
set -eu
app=${HERDR_APP_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/herdr-app}
note=$app/lonca-panel   # the layout from before the install, then the themes that came with the panel
new=

fail() { echo "panel.sh: $*" >&2; exit 1; }
layout() { herdr-app status 2>/dev/null | sed -n 's/.*"layout": *"\([A-Za-z0-9_-]*\)".*/\1/p' | head -n 1; }
# A theme that a layout or the settings name is in use.
used() { grep -qs "\"$1\"" "$app"/layouts/*.json "$app"/layouts/.state/*.json "$app/settings.json"; }
drop_theme() {
  if used "$1"; then echo "kept themes/$1.json: a layout uses it"; else rm -f "$app/themes/$1.json"; fi
}

shown=$(layout)
case ${1:-} in install | remove) [ -n "$shown" ] || fail "open the Herdr app first" ;; esac
case ${1:-} in
install)
  host=${2:-}
  case $host in -*) fail "not a host: $host" ;; esac
  get='cd "$HOME/lonca" && git fetch -q origin main && git archive origin/main herdr/app'
  new=$(mktemp -d "$app/lonca-new.XXXXXX")
  trap 'rm -rf "$new"' EXIT
  trap 'exit 1' HUP INT TERM
  if [ -n "$host" ]; then ssh "$host" "$get" >"$new/tar"; else sh -c "$get" >"$new/tar"; fi || fail "could not read origin/main of ~/lonca${host:+ on $host}"
  tar -xf "$new/tar" -C "$new"
  [ -f "$new/herdr/app/mods/lonca/main.js" ] || fail "origin/main has no panel"
  before=$shown
  had=
  if [ -f "$note" ]; then
    before=$(sed -n 1p "$note")
    had=$(sed 1d "$note")
  elif [ "$shown" = lonca ]; then before=main; fi
  mkdir -p "$app/mods" "$app/themes"
  rm -rf "$app/mods/lonca"
  mv "$new/herdr/app/mods/lonca" "$app/mods/lonca"
  names=
  for file in "$new"/herdr/app/themes/*.json; do
    name=$(basename "$file" .json)
    names="$names$name
"
    mv "$file" "$app/themes/$name.json"
  done
  for name in $had; do
    [ -e "$app/themes/$name.json" ] || continue
    case "
$names" in *"
$name
"*) ;; *)
      drop_theme "$name"
      if used "$name"; then names="$names$name
"; fi ;;
    esac
  done
  printf '%s\n%s' "$before" "$names" >"$note"
  if [ -e "$app/layouts/lonca.json" ]; then
    [ "$shown" = lonca ] || echo "to see it: herdr-app do layout.switch '{\"name\":\"lonca\"}'"
  else   # Herdr adds panels to a person's own layouts only, not to the ones it ships
    herdr-app do layout.clone "{\"name\":\"$shown\",\"as\":\"lonca\"}"
  fi
  echo "the Lonca panel is in $app/mods/lonca"
  ;;
remove)
  [ -e "$app/mods/lonca" ] || fail "the panel is not installed"
  before=main
  [ ! -f "$note" ] || before=$(sed -n 1p "$note")
  [ -e "$app/layouts/$before.json" ] || before=main
  if [ "$shown" = lonca ]; then
    herdr-app do layout.switch "{\"name\":\"$before\"}"
    [ "$(layout)" != lonca ] || fail "the panel's layout still shows; choose another one in the app and run this again. Nothing was removed"
  fi
  rm -f "$app/layouts/lonca.json" "$app/layouts/.state/lonca.json"
  rm -rf "$app/mods/lonca"
  if [ -f "$note" ]; then
    for name in $(sed 1d "$note"); do drop_theme "$name"; done
    rm -f "$note"
  fi
  echo "the Lonca panel is gone; the layout is $(layout)"
  ;;
*) fail "usage: panel.sh install [ssh-host] | remove" ;;
esac
