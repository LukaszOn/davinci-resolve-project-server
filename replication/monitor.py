"""Check one PostgreSQL container on this host. Never send DB names or endpoints."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE.parent / "panel/app")]
from notify import DELIVERY_ERRORS, channels_from


def evaluate(state, role):
    if not isinstance(state, dict):
        return "PostgreSQL status unavailable"
    if role == "standby":
        if state.get("state") != "standby_streaming":
            return "Standby stream unavailable or paused"
        gap = state.get("received_not_replayed_bytes")
    else:
        clients = state.get("streaming_clients")
        if state.get("state") != "out_of_recovery" or type(clients) is not int or clients != 1:
            return "Expected one streaming standby"
        if state.get("reply_recent") is not True:
            return "Standby acknowledgement missing or stale"
        if state.get("archive_error") is not False:
            return "WAL archive failure"
        remaining = state.get("slot_bytes_left")
        if state.get("slot_state") not in ("reserved", "extended") or type(remaining) is not int or remaining < 67108864:
            return "Check replication slot and WAL retention"
        gap = state.get("sender_gap_bytes")
    if type(gap) is not int or not 0 <= gap <= 67108864:
        return "Replication lag unknown or greater than 64 MiB"
    return "OK"


def check(args):
    try:
        result = subprocess.run(["docker", "exec", "-i", "-u", "postgres", args.container, "sh", "-s"],
                                input=(HERE / "status.sh").read_bytes(), capture_output=True, check=True, timeout=15)
        return evaluate(json.loads(result.stdout), args.role)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return "PostgreSQL status unavailable"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["primary", "standby"])
    parser.add_argument("container")
    parser.add_argument("--watch", type=Path, help="Private notifications.json for continuous monitoring")
    args = parser.parse_args()
    if not args.watch:
        result = check(args)
        print(result)
        return int(result != "OK")
    channels = channels_from(args.watch)
    delivered = {}
    while True:
        result = check(args)
        print(result, flush=True)
        for key, send in channels.items():
            if delivered.get(key) != result:
                try:
                    send("Resolve replication / " + args.role + " / " + result)
                    delivered[key] = result
                except DELIVERY_ERRORS:
                    print("Delivery failed. Will retry.", flush=True)
        time.sleep(60)


if __name__ == "__main__":
    sys.exit(main())
