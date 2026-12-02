"""Fleet, Delivery & Engine Delays Watch (Filo, Teslimat & Motor Gecikmeleri Radarı).

Reads curated OEM/engine baseline programs from config/fleet_watch.json (honest manual
reference provenance) and dynamically attaches matching verified stories from the live
briefing feed (`live_signals`) so every program card reflects breaking developments.
"""

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FLEET_CONFIG_PATH = BASE_DIR / "config" / "fleet_watch.json"
PANEL_QUALITY_PATH = BASE_DIR / "config" / "panel_quality.json"


def _load_fleet_config():
    return json.loads(FLEET_CONFIG_PATH.read_text(encoding="utf-8"))


def attach_live_signals(fleet, stories, max_per_program=3):
    """Attach recent verified briefing stories matching each fleet/engine program."""
    if not isinstance(fleet, dict) or not stories:
        return fleet
    result = copy.deepcopy(fleet)
    config_by_id = {p["id"]: p for p in _load_fleet_config().get("programs", [])}
    total_signals = 0
    for program in result.get("programs", []):
        keywords = program.get("signal_keywords") or config_by_id.get(program.get("id"), {}).get("signal_keywords") or []
        if not keywords:
            program.setdefault("live_signals", [])
            continue
        matched = []
        seen_urls = set()
        for story in stories:
            if not isinstance(story, dict) or story.get("is_strategic_report"):
                continue
            orig = story.get("original_source") or {}
            url = orig.get("url") or ""
            if not url or url in seen_urls:
                continue
            haystack = f"{story.get('headline', '')} {orig.get('title', '')} {story.get('lead', '')}".lower()
            if any(kw.lower() in haystack for kw in keywords):
                seen_urls.add(url)
                matched.append({
                    "story_id": story.get("story_id") or story.get("id", ""),
                    "headline": story.get("headline") or orig.get("title", ""),
                    "source": orig.get("source_name", ""),
                    "published_at": story.get("published_at", ""),
                    "url": url,
                })
                if len(matched) >= max_per_program:
                    break
        program["live_signals"] = matched
        total_signals += len(matched)
    result["live_signal_count"] = total_signals
    return result


def present_fleet_watch(fleet, now=None, stories=None):
    if not isinstance(fleet, dict):
        return fleet
    # Upgrade older archived snapshots whose program definitions predate the latest config audit
    cfg = _load_fleet_config()
    if not fleet.get("programs"):
        result = copy.deepcopy(fleet)
    elif (fleet.get("dataset_version") or "") < (cfg.get("dataset_version") or ""):
        result = {
            **copy.deepcopy(fleet),
            "dataset_version": cfg["dataset_version"],
            "last_verified_at": cfg["last_verified_at"],
            "updated_at": cfg["last_verified_at"],
            "programs": copy.deepcopy(cfg["programs"]),
            "total_programs": len(cfg["programs"]),
            "grounding_count": sum(1 for p in cfg["programs"] if p["category"] == "ENGINE_GROUNDING"),
            "delivery_delay_count": sum(1 for p in cfg["programs"] if p["category"] == "DELIVERY_DELAY"),
            "critical_count": sum(1 for p in cfg["programs"] if p["severity"] in ("CRITICAL", "HIGH")),
        }
    else:
        result = copy.deepcopy(fleet)

    policy = json.loads(PANEL_QUALITY_PATH.read_text(encoding="utf-8"))
    verified_at = result.get("last_verified_at") or result.get("updated_at")
    result.update(data_type="manual_reference", last_verified_at=verified_at)
    try:
        verified = datetime.fromisoformat(str(verified_at).replace("Z", "+00:00"))
        if verified.tzinfo is None:
            verified = verified.replace(tzinfo=timezone.utc)
        age = max(0, ((now or datetime.now(timezone.utc)) - verified).days)
        result.update(verified_age_days=age, is_stale=age > policy["fleet_max_age_days"])
    except (ValueError, TypeError, AttributeError):
        result.update(verified_age_days=None, is_stale=True)
    result["status"] = "stale" if result["is_stale"] else "reference"
    for p in result.get("programs", []):
        if p.get("title_en"):
            p["title"] = p["title_en"]
        if p.get("severity_badge_en"):
            p["severity_badge"] = p["severity_badge_en"]
        if p.get("status_badge_en"):
            p["status_badge"] = p["status_badge_en"]
        if p.get("summary_en"):
            p["summary"] = p["summary_en"]
        if p.get("operator_exposure_en"):
            p["operator_exposure"] = p["operator_exposure_en"]
        elif p.get("thy_pegasus_impact_en"):
            p["operator_exposure"] = p["thy_pegasus_impact_en"]
        if p.get("thy_impact_en"):
            p["thy_impact"] = p["thy_impact_en"]
        if p.get("timeline_horizon_en"):
            p["timeline_horizon"] = p["timeline_horizon_en"]
        if p.get("source_reference_en"):
            p["source_reference"] = p["source_reference_en"]
        if p.get("horizon_en"):
            p["horizon"] = p["horizon_en"]
    if stories:
        result = attach_live_signals(result, stories)
    return result


def load_fleet_watch(now=None, stories=None):
    """Return complete structured Fleet, Delivery and Engine Delays dataset."""
    cfg = _load_fleet_config()
    programs = copy.deepcopy(cfg["programs"])

    grounding_count = sum(1 for p in programs if p["category"] == "ENGINE_GROUNDING")
    delivery_delay_count = sum(1 for p in programs if p["category"] == "DELIVERY_DELAY")
    critical_count = sum(1 for p in programs if p["severity"] in ("CRITICAL", "HIGH"))
    dataset_verified_at = cfg["last_verified_at"]

    return present_fleet_watch({
        "status": "ok",
        "dataset_version": cfg["dataset_version"],
        "last_verified_at": dataset_verified_at,
        "updated_at": dataset_verified_at,
        "total_programs": len(programs),
        "grounding_count": grounding_count,
        "delivery_delay_count": delivery_delay_count,
        "critical_count": critical_count,
        "headline_tr": f"🚨 Filo & Motor Radarı: {grounding_count} Kritik Motor Sorunu · {delivery_delay_count} OEM Teslimat Gecikmesi",
        "headline_en": f"🚨 Fleet Watch: {grounding_count} Engine Grounding Issues · {delivery_delay_count} OEM Delivery Delays",
        "programs": programs,
    }, now=now, stories=stories)
