#!/bin/bash
# The lock belongs to the job and its children, including an unfinished dump.
set -e
cat > /backup.sh <<'SCRIPT'
#!/bin/bash
set -eo pipefail
umask 077
exec 9>>/status/.backup.lock
if [[ $1 == --inspect || $1 == --queued ]]; then
    flock -n 9 || exit 0
else
    flock -w 2 9 || { echo 'A backup is already running.' >&2; exit 75; }
fi

uuid() { tr -d '-' < /proc/sys/kernel/random/uuid; }
fingerprint() { TZ=UTC stat -c '%i %s %y' -- "$1"; }
read_store() {
    [[ -f /backups/.dpm-store && ! -L /backups/.dpm-store ]] &&
        store=$(cat /backups/.dpm-store 2>/dev/null) &&
        [[ "$store" =~ ^[a-f0-9]{32}$ ]]
}
# A different mount or a missing file must not inherit a green status.
inspect() {
    local db=$1 checked="/status/$1.checked" file="/backups/last/$1-checked.backup"
    local when size location id hash extra saved current digest
    [[ -s "$checked" ]] || return 0
    if read -r when size location id hash extra < "$checked" &&
        [[ -n "$store" && "$location" == "$store" && "$id" =~ ^[a-f0-9]{32}$ &&
           "$hash" =~ ^[a-f0-9]{64}$ && -z "$extra" && -f "$file" && ! -L "$file" &&
           $(stat -c %s -- "$file") == "$size" ]] &&
        saved=$(cat "/status/.$db.file" 2>/dev/null) && current=$(TZ=UTC stat -c '%i %s %y %z' -- "$file"); then
        [[ "$current" != "$saved" ]] || return 0
        # A link count change updates ctime. Recheck the contents before trusting it.
        if [[ "$saved" == "$(fingerprint "$file") "* ]] && digest=$(sha256sum < "$file") &&
            [[ "${digest%% *}" == "$hash" ]]; then
            printf '%s\n' "$current" > "/status/.$db.file"
            return 0
        fi
    fi
    touch "/status/$db.missing"
    chmod 644 "/status/$db.missing"
    rm -f -- "$checked" "/status/$db.restore"
}
[[ "$POSTGRES_DB" =~ ^[A-Za-z0-9_]{1,63}(,[A-Za-z0-9_]{1,63})*$ ]] || exit 2
IFS=, read -ra databases <<< "$POSTGRES_DB"
declare -A seen folded collisions blocked
for db in "${databases[@]}"; do
    [[ -z "${seen[$db]:-}" ]] || exit 2
    seen[$db]=1
    key=${db,,}
    if [[ -n "${folded[$key]:-}" ]]; then collisions[$key]=1; fi
    folded[$key]=1
done
system_id=$(cat /auth/system-id 2>/dev/null || true)
if [[ -f /auth/.wrong-cluster || ! "$system_id" =~ ^[0-9]{1,20}$ ||
      -L /backups/.dpm-system || ( -e /backups/.dpm-system &&
      ( ! -f /backups/.dpm-system || "$(cat /backups/.dpm-system)" != "$system_id" ) ) ]]; then
    touch /status/.source-conflict
    [[ $1 == --inspect ]] && exit 0
    echo 'Backup source is missing or different. Check backup-setup, the data volume and the backup folder.' >&2
    exit 1
fi
rm -f /status/.source-conflict
if [[ $1 == --inspect ]]; then
    if [[ $(cat /status/state 2>/dev/null) == running ]]; then echo failed > /status/state; fi
    read_store || store=''
    for db in "${databases[@]}"; do inspect "$db"; done
    exit 0
fi
if [[ $1 == --queued ]]; then
    [[ -f /requests/run ]] || exit 0
    rm -f /requests/run
fi
finish() {
    rc=$?
    if (( rc != 0 )); then echo failed > /status/state; fi
}
trap finish EXIT
echo running > /status/state
chmod 644 /status/state
rm -f /status/results
for keep in "$BACKUP_KEEP_DAYS" "$BACKUP_KEEP_WEEKS" "$BACKUP_KEEP_MONTHS"; do
    [[ "$keep" =~ ^[1-9][0-9]{0,3}$ ]] || { echo 'Invalid retention. Use 1 to 9999.' >&2; exit 2; }
done
PGPASSWORD=$(cat "$POSTGRES_PASSWORD_FILE")
[[ -n "$PGPASSWORD" ]] || { echo 'Missing backup credentials.' >&2; exit 1; }
export PGPASSWORD PGHOST="$POSTGRES_HOST" PGUSER="$POSTGRES_USER" PGPORT="${POSTGRES_PORT:-5432}"
KEEP_MINS=${BACKUP_KEEP_MINS:-1440}
[[ $KEEP_MINS =~ ^[0-9]{1,9}$ ]] || { echo 'Invalid minute retention.' >&2; exit 2; }
KEEP_DAYS=$BACKUP_KEEP_DAYS
KEEP_WEEKS=$((BACKUP_KEEP_WEEKS * 7 + 1))
KEEP_MONTHS=$((BACKUP_KEEP_MONTHS * 31 + 1))
export PGCONNECT_TIMEOUT=5 PGOPTIONS='-c lock_timeout=5s'
# A failed first write (for example a full disk) must not leave a truncated
# identity file that blocks this folder after space has been freed.
claim() {
    local file=$1 value=$2 temp result=0
    temp=$(mktemp /backups/.dpm-id.XXXXXX) || return 1
    printf '%s\n' "$value" > "$temp" && ln -T -- "$temp" "$file" || result=1
    rm -f -- "$temp" || return 1
    return "$result"
}
if [[ ! -e /backups/.dpm-system ]]; then
    claim /backups/.dpm-system "$system_id"
fi
mkdir -p /backups/{last,daily,weekly,monthly}
if [[ ! -e /backups/.dpm-store ]]; then
    store=$(uuid)
    claim /backups/.dpm-store "$store"
fi
read_store || { echo 'Cannot identify the backup destination.' >&2; exit 1; }
# Probe the actual directories. A Windows share can alias two PostgreSQL names.
for dir in last daily weekly monthly; do
    path="/backups/$dir"
    probe=$(mktemp "$path/.dpm-case.XXXXXX")
    insensitive=false
    if [[ -e "$path/.DPM-CASE.${probe##*.}" ]]; then insensitive=true; fi
    rm -f -- "$probe"
    if [[ "$insensitive" == true ]]; then
        for db in "${databases[@]}"; do
            if [[ -n "${collisions[${db,,}]:-}" ]]; then blocked[$db]=1; continue; fi
            # Also protect aliases left by a previous selection with different casing.
            for suffix in latest checked; do
                file="$path/$db-$suffix.backup"
                if [[ -e "$file" || -L "$file" ]]; then
                    exact=$(find "$path" -maxdepth 1 -name "$db-$suffix.backup" -print -quit)
                    if [[ -z "$exact" ]]; then blocked[$db]=1; fi
                fi
            done
        done
    fi
done
read -ra options <<< "$POSTGRES_EXTRA_OPTS"
publish() {
    local pending="$2.$id.new"
    ln -T -- "$1" "$pending" || return 1
    mv -Tf -- "$pending" "$2" || { rm -f -- "$pending"; return 1; }
}
# Only receipts in the private status volume authorize rotation. Names alone never do.
retire() {
    local receipt=$1 dir=$2 prior saved file
    [[ -f "$receipt" && ! -L "$receipt" ]] || return 0
    read -r prior saved < "$receipt" || return 1
    [[ "$prior" =~ ^[0-9]+(-[0-9]+)?-[a-f0-9]{32}$ && -n "$saved" ]] || return 1
    file="/backups/$dir/$db-$prior.backup"
    if [[ -f "$file" && ! -L "$file" && $(fingerprint "$file") == "$saved" ]]; then
        rm -f -- "$file" || return 1
    fi
    rm -f -- "$receipt"
}
rotate() {
    local dir=$1 period=$2 age=$3 keep=$4 receipt expired next old
    local ledger="/status/.owned/$store/$db/$dir" suffix="$2-$id" file
    mkdir -p "$ledger" || return 1
    file="/backups/$dir/$db-$suffix.backup"
    receipt="$ledger/$period"
    if [[ "$dir" == last ]]; then receipt="$ledger/$suffix"; fi
    ln -T -- "$draft" "$file" || return 1
    next=$(mktemp "$ledger/.receipt.XXXXXX") || return 1
    printf '%s %s\n' "$suffix" "$(fingerprint "$file")" > "$next" || return 1
    publish "$file" "/backups/$dir/$db-latest.backup" || return 1
    old="$next.old"
    if [[ -f "$receipt" ]]; then ln -T -- "$receipt" "$old" || return 1; fi
    mv -Tf -- "$next" "$receipt" && retire "$old" "$dir" || return 1
    expired=$(find "$ledger" -maxdepth 1 -type f -name '[0-9]*' "$age" "+$keep" -print) || return 1
    while IFS= read -r receipt; do
        [[ -z "$receipt" ]] || retire "$receipt" "$dir" || return 1
    done <<< "$expired"
}
database_id() {
    psql -XAtqw -v ON_ERROR_STOP=1 -d "$1" -c 'SELECT oid FROM pg_catalog.pg_database WHERE datname=current_database()' 2>/dev/null
}
backup_one() (
    local db=$1 draft="/backups/last/.dpm-$1.partial" record="" size stamp day week month id hash reason
    local identity="/backups/.dpm-library-$1" oid
    # A name may have been reused for an empty or unrelated database.
    # Keep every old archive and continue with the other libraries.
    oid=$(database_id "$db") && [[ "$oid" =~ ^[0-9]+$ ]] || return 1
    if [[ -L "$identity" || ( -e "$identity" && ( ! -f "$identity" || "$(cat "$identity")" != "$oid" ) ) ]]; then
        return 5
    fi
    trap 'rm -f -- "$draft"; [[ -z "$record" ]] || rm -f -- "$record"' EXIT
    if ! reason=$(psql -Xqw -v ON_ERROR_STOP=1 -v VERBOSITY=verbose -d "$db" \
        -c 'SELECT dpm_backup.prepare()' 2>&1); then
        [[ "$reason" == *55P03* ]] && return 4
        return 1
    fi
    rm -f -- "$draft" || return 2
    # Propagate short writes and bound lock waits without limiting dump duration.
    if ! reason=$( (set -o noclobber; pg_dump --lock-wait-timeout=5s -d "$db" "${options[@]}" | cat > "$draft") 2>&1); then
        [[ "$reason" == *'lock timeout'* || "$reason" == *'statement timeout'* ]] && return 4
        return 2
    fi
    pg_restore --exit-on-error --file=/dev/null "$draft" || return 3
    [[ "$(database_id "$db")" == "$oid" ]] || return 5
    size=$(stat -Lc %s "$draft") || return 3
    hash=$(sha256sum < "$draft") || return 3
    id=$(uuid) || return 3
    read -r stamp day week month < <(date '+%Y%m%d-%H%M%S %Y%m%d %G%V %Y%m') || return 3
    record=$(mktemp /status/.checked.XXXXXX) || return 3
    printf '%s %s %s %s %s\n' "$(date +%s)" "$size" "$store" "$id" "${hash%% *}" > "$record" &&
        chmod 644 "$record" || return 3
    if [[ ! -e "$identity" ]]; then claim "$identity" "$oid" || return 2; fi
    rotate last "$stamp" -mmin "$KEEP_MINS" && rotate daily "$day" -mtime "$KEEP_DAYS" &&
        rotate weekly "$week" -mtime "$KEEP_WEEKS" && rotate monthly "$month" -mtime "$KEEP_MONTHS" || return 2
    publish "$draft" "/backups/last/$db-checked.backup" || return 2
    rm -f -- "$draft" || return 2
    TZ=UTC stat -c '%i %s %y %z' "/backups/last/$db-checked.backup" > "/status/.$db.file" || return 3
    mv -Tf -- "$record" "/status/$db.checked" || return 3
    rm -f -- "/status/$db.missing" || return 3
    psql -Xqw -v ON_ERROR_STOP=1 -d "$db" -c 'SELECT dpm_backup.report_success()' >/dev/null ||
        echo 'Archive checked but desktop status could not be updated.' >&2
)
report=$(mktemp /status/.results.XXXXXX)
failed=0
for db in "${databases[@]}"; do
    if [[ -n "${blocked[$db]:-}" ]]; then
        echo 'Backup name conflict. Use distinct library names or a case-sensitive destination.' >&2
        result=conflict
        failed=1
    elif backup_one "$db"; then
        result=ok
    else
        case $? in
            1) result=access ;;
            2) result=dump ;;
            4) result=busy ;;
            5) result=replaced
               echo 'Library identity changed. Keep old archives. Check the original database or use a new backup folder.' >&2 ;;
            *) result=check ;;
        esac
        failed=1
    fi
    printf '%s %s\n' "$db" "$result" >> "$report"
done
chmod 644 "$report"
mv -Tf -- "$report" /status/results
(( failed == 0 )) || exit 1
echo complete > /status/state
SCRIPT
chmod 755 /backup.sh
# Readers can detect a partial Compose update without mounting the backup folder.
selection=$(mktemp /status/.libraries.XXXXXX)
printf '%s\n' "$POSTGRES_DB" > "$selection"
chmod 644 "$selection"
if [[ -f /status/.libraries ]] && ! cmp -s /status/.libraries "$selection"; then
    echo pending > /status/state
    rm -f /status/results
fi
mv -Tf -- "$selection" /status/.libraries
manual_loop() {
    while true; do
        if /backup.sh --inspect; then
            touch /status/.heartbeat
        else
            echo 'Cannot check backup status.' >&2
            echo failed > /status/state
        fi
        if [[ -f /requests/run ]]; then
            # The worker holds the lock. Keep reporting liveness during a long dump.
            ( /backup.sh --queued || echo 'Manual backup deferred or failed.' >&2 ) &
        fi
        sleep 3
    done
}
# The image's go-cron can report HTTP 200 for invalid fields. A standalone
# Compose installation has no Python preflight, so check the same grammar here.
valid_schedule() {
    [[ -n "$SCHEDULE" && "$SCHEDULE" != *$'\n'* && "$SCHEDULE" != *$'\r'* && ${#SCHEDULE} -le 512 ]] || return 1
    if [[ "$SCHEDULE" == *@* && ! "$SCHEDULE" =~ ^@([a-z]+|every\ [^[:space:]]+)$ ]]; then return 1; fi
    awk '
        function number(s, field) {
            if (s ~ /^[0-9]+$/ && length(s) <= 3) return s + 0
            s = toupper(s)
            if (field == 4 && s in months) return months[s]
            if (field == 5 && s in weekdays) return weekdays[s]
            return -1
        }
        function field_ok(field, low, high,   n,parts,i,count,span,step,range,ends,start,stop,m) {
            n = split($field, parts, ",")
            for (i = 1; i <= n; i++) {
                count = split(parts[i], span, "/")
                if (count < 1 || count > 2 || (count == 2 && (span[2] !~ /^[0-9]+$/ || length(span[2]) > 6))) return 0
                step = count == 2 ? span[2] + 0 : 1
                if (step < 1) return 0
                if (span[1] ~ /^[*?]$/) {
                    if (step == 1) wildcard[field]=1
                    start=low
                    stop=high
                } else {
                    range = split(span[1], ends, "-")
                    if (range < 1 || range > 2) return 0
                    start = number(ends[1], field)
                    stop = range == 2 ? number(ends[2], field) : (count == 2 ? high : start)
                    if (start < low || stop < start || stop > high) return 0
                }
                if (field == 3 && start < earliest) earliest = start
                if (field == 4) for (m = start; m <= stop; m += step)
                    if (days[m] >= earliest) has_date = 1
            }
            return 1
        }
        NF == 1 && $1 ~ /^@(yearly|annually|monthly|weekly|daily|midnight|hourly)$/ { exit 0 }
        NF == 2 && $1 == "@every" {
            duration=$2
            while (match(duration, /^[0-9]+([.][0-9]+)?(ms|s|m|h)/)) {
                part=substr(duration,1,RLENGTH)
                seconds += (part+0) * (part~/ms$/ ? 0.001 : part~/s$/ ? 1 : part~/m$/ ? 60 : 3600)
                duration=substr(duration,RLENGTH+1)
            }
            exit !(duration=="" && seconds>0 && seconds<9223372036.854776)
        }
        {
            split("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC", names)
            for (i = 1; i <= 12; i++) months[names[i]] = i
            split("SUN MON TUE WED THU FRI SAT", names)
            for (i = 1; i <= 7; i++) weekdays[names[i]] = i-1
            split("31 29 31 30 31 30 31 31 30 31 30 31", days)
            earliest = 31
            if (NF != 5 || !field_ok(1,0,59) || !field_ok(2,0,23) || !field_ok(3,1,31) ||
                !field_ok(4,1,12) || !field_ok(5,0,6)) exit 1
            exit !(has_date || (!wildcard[3] && !wildcard[5]))
        }
    ' <<< "$SCHEDULE"
}
if ! valid_schedule || [[ ! "$TZ" =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ || ! -f "/usr/share/zoneinfo/$TZ" ]]; then
    echo 'Invalid BACKUP_SCHEDULE, TZ or no matching date. Manual backups only.' >&2
    rm -f /status/.schedule
    touch /status/.no-schedule
    manual_loop
    exit 1
fi
plan=$(mktemp /status/.schedule.XXXXXX)
printf '%s\n%s\n' "$SCHEDULE" "$TZ" > "$plan"
chmod 644 "$plan"
mv -Tf -- "$plan" /status/.schedule
rm -f /status/.no-schedule
manual_loop &
exec /usr/local/bin/go-cron -s "$SCHEDULE" -p 0 -- /backup.sh
