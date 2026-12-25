"""CLI runner for Morning Executive Briefing & Flash FIR Crisis Alerts (dispatch_alerts.py)."""

import argparse
import json
from pathlib import Path
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

from api import _alert_dispatch, _engine, briefing_store

LOCAL_ALERT_STATE = PROJECT_DIR / ".tmp" / "alerts_state.json"


def _load_state(use_local=False):
    if not use_local:
        remote = briefing_store.read_for_update(_alert_dispatch.ALERT_STATE_STORE_PATH, repo_dir=PROJECT_DIR)
        if isinstance(remote, dict):
            return remote
    if LOCAL_ALERT_STATE.is_file():
        try:
            return json.loads(LOCAL_ALERT_STATE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {}


def _save_state(state_payload, dry_run=False):
    if dry_run:
        return "dry-run"
    try:
        LOCAL_ALERT_STATE.parent.mkdir(parents=True, exist_ok=True)
        LOCAL_ALERT_STATE.write_text(json.dumps(state_payload, indent=2), encoding="utf-8")
    except OSError:
        pass
    try:
        return briefing_store.publish(
            {_alert_dispatch.ALERT_STATE_STORE_PATH: state_payload},
            "Update alert dispatch state",
            repo_dir=PROJECT_DIR,
        )
    except Exception:
        return "local-only"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Preview formatted alerts without sending network requests")
    parser.add_argument("--force-morning", action="store_true", help="Force Morning Executive Digest evaluation regardless of hour")
    args = parser.parse_args()

    prior = _load_state(use_local=args.dry_run)
    ready = _engine.get_ready_briefing("daily")
    result = _alert_dispatch.dispatch_scheduled_alerts(
        ready,
        prior,
        force_morning=args.force_morning,
        dry_run=args.dry_run,
    )
    if result["morning_scheduled"] or result["crisis_scheduled"] or not prior:
        saved = _save_state(result["next_state"], dry_run=args.dry_run)
        print(f"Alert dispatch: morning={result['morning_scheduled']} crisis={result['crisis_scheduled']} state={saved}")
    else:
        print("Alert dispatch: no new morning edition or crisis trigger.")
    if args.dry_run and result.get("morning_preview"):
        print(result["morning_preview"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
