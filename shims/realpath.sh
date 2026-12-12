#!/bin/sh
# Resolve a path, including relative symlink targets, with plain readlink and a physical cwd.
lonca_realpath() (
    unset CDPATH
    path=$1
    case $path in /*) ;; *) path=./$path ;; esac
    links=0
    while :; do
        if [ -d "$path" ]; then
            cd -P "$path" && pwd -P
            return
        fi
        cd -P "${path%/*}/" || return
        dir=$(pwd -P) || return
        path=${dir%/}/${path##*/}
        if [ ! -L "$path" ]; then
            printf '%s\n' "$path"
            return
        fi
        links=$((links + 1))
        [ "$links" -le 40 ] || return 1
        path=$(readlink "$path") || return
        case $path in /*) ;; *) path=./$path ;; esac
    done
)
