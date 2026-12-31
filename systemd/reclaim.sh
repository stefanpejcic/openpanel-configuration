#!/bin/bash
# runs every 5 minutes from openpanel-reclaim.timer, pushes a little of each account's cold anon memory into zswap while the account shows no memory pressure

[ "$(cat /sys/module/zswap/parameters/enabled 2>/dev/null)" = Y ] || exit 0
STATE=/run/openpanel-reclaim
mkdir -p "$STATE"
# defaults, tune with: systemctl edit openpanel-reclaim
STEP_PCT=${STEP_PCT:-5}
MAX_PSI=${MAX_PSI:-0.10}
MIN_ANON_MB=${MIN_ANON_MB:-32}
SWAPPINESS=

for cg in /sys/fs/cgroup/user.slice/user-*.slice; do
    [ -f "$cg/memory.reclaim" ] || continue
    # only accounts opencli put on zswap with writeback off, nothing here may end up on disk
    [ "$(cat "$cg/memory.zswap.writeback" 2>/dev/null)" = 0 ] || continue
    [ "$(cat "$cg/memory.swap.max")" != 0 ] || continue
    id=${cg##*/user-}; id=${id%.slice}
    # max takes anon only, older kernels (6.12) refuse it and with 200 they take file cache first
    if [ -z "$SWAPPINESS" ]; then
        SWAPPINESS=200
        echo "0 swappiness=max" 2>/dev/null > "$cg/memory.reclaim" && SWAPPINESS=max
    fi

    read -r _ _ _ avg300 _ < "$cg/memory.pressure"
    avg300=${avg300#avg300=}
    anon_mb=0 refault=0
    while read -r k v; do
        case $k in
            anon) anon_mb=$(( v / 1048576 )) ;;
            workingset_refault_anon) refault=$v ;;
        esac
    done < "$cg/memory.stat"

    last_refault=0 last_mb=0
    [ -f "$STATE/$id" ] && read -r last_refault last_mb < "$STATE/$id"
    # pages coming back means the last round took memory the account still uses
    back_mb=$(( (refault - last_refault) * 4 / 1024 ))
    amount=0
    if awk -v p="$avg300" -v m="$MAX_PSI" 'BEGIN{exit !(p <= m)}' && (( anon_mb > MIN_ANON_MB )) && (( last_mb == 0 || back_mb * 2 < last_mb )); then
        amount=$(( anon_mb * STEP_PCT / 100 ))
        (( amount < 4 )) && amount=4
        # a short reclaim just fails quietly
        echo "${amount}M swappiness=$SWAPPINESS" > "$cg/memory.reclaim" 2>/dev/null
    fi
    echo "$refault $amount" > "$STATE/$id"
done
exit 0
