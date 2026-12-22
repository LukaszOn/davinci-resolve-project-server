#!/bin/sh
# Local diagnostics for an administrator. No network endpoints or credentials in the report.
set -eu
pid=${PGDATA:?}/postmaster.pid
port=$(sed -n '4p' "$pid")
dir=$(sed -n '5p' "$pid")
test -S "$dir/.s.PGSQL.$port" || { echo 'No local database socket.' >&2; exit 1; }
exec psql -XAtqw -h "$dir" -p "$port" -U "${POSTGRES_USER:-postgres}" -d postgres -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL statement_timeout = '5s';
SET LOCAL timezone = 'UTC';
WITH local_state AS (
    SELECT pg_is_in_recovery() AS replica,
           CASE WHEN pg_is_in_recovery() THEN pg_is_wal_replay_paused() END AS paused
), receiver AS (
    SELECT status, slot_name, last_msg_receipt_time FROM pg_stat_wal_receiver
), senders AS (
    SELECT count(*) AS streaming, min(r.replay_lsn) AS replayed,
           max(r.reply_time) AS last_reply
    FROM pg_stat_replication r
    JOIN pg_replication_slots s ON s.active_pid=r.pid AND s.slot_name='dpm_standby'
    WHERE r.state = 'streaming'
)
SELECT json_build_object(
    'major', current_setting('server_version_num')::int / 10000,
    'state', CASE
        WHEN NOT replica THEN 'out_of_recovery'
        WHEN paused THEN 'standby_paused'
        WHEN status IS NULL THEN 'standby_disconnected'
        WHEN status <> 'streaming' THEN 'standby_connecting'
        WHEN slot_name IS DISTINCT FROM 'dpm_standby' THEN 'standby_wrong_slot'
        WHEN last_msg_receipt_time IS NULL OR last_msg_receipt_time < now() - interval '90 seconds'
            THEN 'standby_stale'
        ELSE 'standby_streaming' END,
    'last_message_utc', last_msg_receipt_time,
    'last_replay_utc', CASE WHEN replica THEN pg_last_xact_replay_timestamp() END,
    'received_not_replayed_bytes', CASE WHEN replica THEN
        pg_wal_lsn_diff(pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn()) END,
    'streaming_clients', streaming,
    'reply_recent', coalesce(last_reply > now() - interval '120 seconds', false),
    'slot_state', (SELECT wal_status FROM pg_replication_slots WHERE slot_name='dpm_standby'),
    'slot_bytes_left', (SELECT safe_wal_size FROM pg_replication_slots WHERE slot_name='dpm_standby'),
    'archive_error', (SELECT last_failed_time IS NOT NULL AND
       (last_archived_time IS NULL OR last_archived_time < last_failed_time) FROM pg_stat_archiver),
    'sender_gap_bytes', CASE WHEN NOT replica THEN pg_wal_lsn_diff(pg_current_wal_flush_lsn(), replayed) END
) FROM local_state CROSS JOIN senders LEFT JOIN receiver ON true;
ROLLBACK;
SQL
