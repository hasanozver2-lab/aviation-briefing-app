"""Automated Morning Executive Digest & Flash FIR Crisis Alert Engine (_alert_dispatch.py).

Delivers:
1. Daily Morning Executive Briefing (once per day during the morning window or --force-morning)
   summarizing Today in 30 Seconds, Brent / Jet Fuel Crack Spread, Closed FIR count, and Top Headlines.
2. Immediate Flash Alerts whenever a new DO_NOT_OPERATE (closed civil airspace) FIR zone or a new
   Critical + Breaking story appears in the published briefing.

Channels: Telegram Bot API (TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID) and SMTP Email (SMTP_HOST, etc.).
All secrets are read strictly from environment variables — never hardcoded.
"""

from datetime import datetime, timezone
from email.message import EmailMessage
from html import escape
import json
import os
from pathlib import Path
import smtplib
import ssl
import urllib.error
import urllib.request

try:
    from . import _engine, _telemetry, briefing_store, story_lifecycle
except ImportError:
    import _engine
    import _telemetry
    import briefing_store
    import story_lifecycle

ALERT_STATE_STORE_PATH = "briefings/alerts_state.json"
DEFAULT_PUBLIC_APP_URL = "https://aviation-briefing-app.vercel.app"
TELEGRAM_API_BASE = "https://api.telegram.org"
HTTP_TIMEOUT_SECONDS = 12
MAX_TOP_STORIES = 4


def _cfg(name, env_override=None):
    if env_override and name in env_override:
        return str(env_override.get(name) or "").strip()
    return (os.environ.get(name) or _engine.ENV.get(name) or "").strip()


def public_app_url(env_override=None):
    raw = _cfg("PUBLIC_APP_URL", env_override) or DEFAULT_PUBLIC_APP_URL
    return raw.rstrip("/")


def _extract_fuel_line(market):
    items = (market or {}).get("items") or []
    by_id = {it.get("series_id"): it for it in items if isinstance(it, dict)}
    parts = []
    brent = by_id.get("brent_spot") or by_id.get("brent_futures")
    if brent and brent.get("value") is not None:
        d_pct = (brent.get("changes") or {}).get("daily_pct")
        chg_txt = f" ({d_pct:+.1f}%)" if isinstance(d_pct, (int, float)) else ""
        parts.append(f"Brent ${float(brent['value']):.2f}/bbl{chg_txt}")
    crack = by_id.get("jet_fuel_brent_crack_spread")
    if crack and crack.get("value") is not None:
        parts.append(f"Jet Crack ${float(crack['value']):.2f}/bbl")
    return " · ".join(parts)


def format_telegram_morning_digest(briefing, app_url=DEFAULT_PUBLIC_APP_URL):
    """Return Telegram HTML message for the daily morning executive dispatch."""
    date_label = briefing.get("date_str") or briefing.get("date") or "Today"
    lines = [
        f"✈️ <b>THE AVIATION BRIEFING</b> — <i>{escape(str(date_label))}</i>",
        "<b>Morning Executive Dispatch</b>",
    ]

    fuel_line = _extract_fuel_line(briefing.get("market"))
    radar = briefing.get("airspace_radar") or {}
    closed_cnt = int(radar.get("do_not_operate_count") or 0)
    meta_bits = [b for b in (fuel_line, f"Closed FIRs: {closed_cnt}" if closed_cnt else "") if b]
    if meta_bits:
        lines.append(f"⛽ {escape(' | '.join(meta_bits))}")

    digest = briefing.get("executive_digest") or {}
    digest_items = digest.get("items") or []
    if digest_items:
        lines.append("\n⚡ <b>Today in 30 Seconds</b>")
        for idx, item in enumerate(digest_items[:3], start=1):
            lbl = escape(str(item.get("label_en") or "Update"))
            txt = escape(str(item.get("summary") or item.get("headline") or ""))
            metric = f" [<b>{escape(str(item['metric']))}</b>]" if item.get("metric") else ""
            lines.append(f"{idx}. <b>{lbl}</b>{metric}: {txt}")

    stories = [
        s for s in (briefing.get("stories") or [])
        if isinstance(s, dict) and not s.get("is_strategic_report")
    ][:MAX_TOP_STORIES]
    if stories:
        lines.append("\n📋 <b>Top Verified Headlines</b>")
        for story in stories:
            head = escape(str(story.get("headline") or ""))
            src = escape(str((story.get("original_source") or {}).get("source_name") or "Source"))
            url = str((story.get("original_source") or {}).get("url") or "").strip()
            if url.startswith(("http://", "https://")):
                lines.append(f"• <a href=\"{escape(url)}\">{head}</a> <i>({src})</i>")
            else:
                lines.append(f"• {head} <i>({src})</i>")

    if _telemetry.is_kv_configured():
        try:
            dash = _telemetry.get_admin_dashboard_data()
            k = dash.get("kpis") or {}
            lines.append(
                f"\n📊 <i>Audience: {k.get('unique_all_time', 0)} readers · "
                f"{k.get('pwa_installs', 0)} installs · {k.get('standalone_opens', 0)} opens · "
                f"{k.get('offline_downloads', 0)} offline · "
                f"{k.get('subscribers_total', 0)} subscribers</i>"
            )
        except Exception:
            pass

    clean_url = escape(app_url.rstrip("/"))
    lines.append(f"\n🔗 <a href=\"{clean_url}\">Open Executive Cockpit →</a>")
    return "\n".join(lines)


def format_telegram_crisis_alert(new_firs, new_breaking, app_url=DEFAULT_PUBLIC_APP_URL):
    """Return Telegram HTML message for newly detected closed FIRs or critical breaking flashes."""
    lines = ["🚨 <b>AVIATION FLASH &amp; AIRSPACE ALERT</b>"]
    if new_firs:
        lines.append("\n🛑 <b>New Closed / Do-Not-Operate Airspace (FIR):</b>")
        for zone in new_firs[:5]:
            country = escape(str(zone.get("country_en") or zone.get("country") or "Airspace"))
            fir = escape(str(zone.get("fir") or ""))
            restr = escape(str(zone.get("restriction_en") or zone.get("restriction_tr") or "Civil operations prohibited"))
            lines.append(f"• <b>{country} ({fir})</b>: {restr}")
    if new_breaking:
        lines.append("\n⚡ <b>Critical Breaking Developments:</b>")
        for story in new_breaking[:4]:
            head = escape(str(story.get("headline") or ""))
            why = escape(str(story.get("why_it_matters") or story.get("lead") or "")[:180])
            url = str((story.get("original_source") or {}).get("url") or "").strip()
            link_part = f" (<a href=\"{escape(url)}\">Source</a>)" if url.startswith(("http://", "https://")) else ""
            lines.append(f"• <b>{head}</b> — {why}{link_part}")

    clean_url = escape(app_url.rstrip("/"))
    lines.append(f"\n🔗 <a href=\"{clean_url}\">Inspect Airspace Radar &amp; Briefing →</a>")
    return "\n".join(lines)


def build_email_message(subject, briefing, app_url=DEFAULT_PUBLIC_APP_URL, sender="", recipient=""):
    """Construct a multipart plain-text + HTML EmailMessage for the morning executive digest."""
    date_label = briefing.get("date_str") or briefing.get("date") or "Today"
    fuel_line = _extract_fuel_line(briefing.get("market"))
    digest_items = ((briefing.get("executive_digest") or {}).get("items")) or []
    stories = [
        s for s in (briefing.get("stories") or [])
        if isinstance(s, dict) and not s.get("is_strategic_report")
    ][:6]

    plain_lines = [
        f"THE AVIATION BRIEFING — {date_label}",
        fuel_line,
        "",
        "TODAY IN 30 SECONDS:",
    ]
    for idx, it in enumerate(digest_items[:3], start=1):
        plain_lines.append(f"{idx}) {it.get('label_en', 'Signal')}: {it.get('summary') or it.get('headline', '')}")
    plain_lines.append("\nTOP VERIFIED HEADLINES:")
    for s in stories:
        plain_lines.append(f"- {s.get('headline', '')}")
        if s.get("why_it_matters"):
            plain_lines.append(f"  Why it matters: {s['why_it_matters']}")
        src_url = (s.get("original_source") or {}).get("url") or ""
        if src_url:
            plain_lines.append(f"  Source: {src_url}")
    plain_lines.extend(["", f"Open full cockpit: {app_url}", "Manage or delete subscription in-app under Desk & Pro Access."])

    html_bullets = "".join(
        f"<li><strong>{escape(str(it.get('label_en', 'Signal')))}:</strong> {escape(str(it.get('summary') or it.get('headline', '')))}</li>"
        for it in digest_items[:3]
    )
    html_stories = "".join(
        f"<div style='margin-bottom:12px'><strong>{escape(str(s.get('headline', '')))}</strong><br>"
        f"<span style='color:#444'>{escape(str(s.get('why_it_matters') or s.get('lead', '')))}</span></div>"
        for s in stories
    )
    html_body = (
        f"<div style='font-family:-apple-system,Segoe UI,sans-serif;max-width:620px;color:#0B0B0C'>"
        f"<div style='background:#0B0B0C;color:#FFCC00;padding:14px 18px;font-weight:800;letter-spacing:.06em'>THE AVIATION BRIEFING · {escape(str(date_label))}</div>"
        f"<div style='padding:18px;border:1px solid #E4E4E0'>"
        f"{f'<p style=\"font-family:monospace;font-size:12px;color:#555\">{escape(fuel_line)}</p>' if fuel_line else ''}"
        f"<h3 style='margin:12px 0 6px'>⚡ Today in 30 Seconds</h3><ul>{html_bullets}</ul>"
        f"<h3 style='margin:16px 0 8px'>📋 Top Verified Headlines</h3>{html_stories}"
        f"<p style='margin-top:18px'><a href='{escape(app_url)}' style='background:#0B0B0C;color:#FFCC00;padding:10px 14px;text-decoration:none;font-weight:700'>Open Executive Cockpit →</a></p>"
        f"<p style='font-size:11px;color:#777;margin-top:18px'>For situational awareness only — never use for flight dispatch or investment decisions.</p>"
        f"</div></div>"
    )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender or "briefing@aviationbriefing.app"
    msg["To"] = recipient or sender or "subscribers@aviationbriefing.app"
    msg.set_content("\n".join(b for b in plain_lines if b is not None))
    msg.add_alternative(html_body, subtype="html")
    return msg


def send_telegram_html(html_text, bot_token, chat_id, opener=None):
    """POST an HTML message to a Telegram chat/channel."""
    if not bot_token or not chat_id:
        return {"sent": False, "reason": "telegram_unconfigured"}
    url = f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage"
    payload = json.dumps({
        "chat_id": chat_id,
        "text": html_text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return {"sent": bool(data.get("ok")), "message_id": (data.get("result") or {}).get("message_id")}


def send_smtp_digest(briefing, app_url, env_override=None, smtp_factory=None):
    """Send morning email digest via configured SMTP server."""
    host = _cfg("SMTP_HOST", env_override)
    recipients_raw = _cfg("ALERT_EMAIL_RECIPIENTS", env_override)
    if not host or not recipients_raw:
        return {"sent": False, "count": 0, "reason": "smtp_unconfigured"}

    port = int(_cfg("SMTP_PORT", env_override) or "587")
    user = _cfg("SMTP_USER", env_override)
    password = _cfg("SMTP_PASSWORD", env_override)
    sender = _cfg("SMTP_FROM", env_override) or user
    recipients = [r.strip() for r in recipients_raw.split(",") if "@" in r]
    if not recipients:
        return {"sent": False, "count": 0, "reason": "no_valid_recipients"}

    subject = f"The Aviation Briefing — {briefing.get('date_str') or briefing.get('date') or 'Morning Dispatch'}"
    factory = smtp_factory or smtplib.SMTP
    sent_count = 0
    with factory(host, port, timeout=HTTP_TIMEOUT_SECONDS) as server:
        server.ehlo()
        if port != 25:
            server.starttls(context=ssl.create_default_context())
        if user and password:
            server.login(user, password)
        for rcpt in recipients:
            msg = build_email_message(subject, briefing, app_url=app_url, sender=sender, recipient=rcpt)
            server.send_message(msg)
            sent_count += 1
    return {"sent": sent_count > 0, "count": sent_count}


def evaluate_pending_alerts(briefing, prior_state=None, *, is_morning_window=False, force_morning=False):
    """Pure deterministic planner: decide if morning digest and/or flash crisis alert should fire."""
    prev = dict(prior_state or {})
    today = str(briefing.get("date") or "")
    prev_firs = set(prev.get("alerted_closed_firs") or [])
    prev_breaking = set(prev.get("alerted_breaking_ids") or [])

    zones = ((briefing.get("airspace_radar") or {}).get("zones")) or []
    closed_zones = [z for z in zones if isinstance(z, dict) and z.get("risk_level") == "DO_NOT_OPERATE"]
    current_fir_ids = [str(z.get("id") or z.get("fir") or "") for z in closed_zones if (z.get("id") or z.get("fir"))]
    # Only alert on newly closed FIRs when we already had a baseline state (avoid alerting all baseline FIRs on day 0)
    has_fir_baseline = "alerted_closed_firs" in prev
    new_firs = [z for z in closed_zones if str(z.get("id") or z.get("fir") or "") not in prev_firs] if has_fir_baseline else []

    stories = [s for s in (briefing.get("stories") or []) if isinstance(s, dict) and not s.get("is_strategic_report")]
    breaking_critical = [
        s for s in stories
        if s.get("level") == "critical" and "breaking" in (s.get("badges") or [])
    ]
    new_breaking = [
        s for s in breaking_critical
        if str(s.get("story_id") or s.get("id") or "") not in prev_breaking
    ]

    should_send_morning = bool(
        stories and (force_morning or (is_morning_window and prev.get("last_morning_digest_date") != today))
    )
    should_send_crisis = bool(new_firs or new_breaking)

    next_state = {
        "last_morning_digest_date": today if should_send_morning else prev.get("last_morning_digest_date", ""),
        "alerted_closed_firs": sorted(set(current_fir_ids)),
        "alerted_breaking_ids": sorted(
            prev_breaking | {str(s.get("story_id") or s.get("id") or "") for s in breaking_critical if (s.get("story_id") or s.get("id"))}
        )[-80:],
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return {
        "send_morning": should_send_morning,
        "send_crisis": should_send_crisis,
        "new_firs": new_firs,
        "new_breaking": new_breaking,
        "next_state": next_state,
    }


def dispatch_scheduled_alerts(
    briefing=None,
    prior_state=None,
    *,
    now=None,
    force_morning=False,
    dry_run=False,
    env_override=None,
    telegram_opener=None,
    smtp_factory=None,
):
    """Evaluate and dispatch morning digest & flash FIR alerts; returns structured report."""
    ref_now = now or datetime.now(timezone.utc)
    ready = briefing or _engine.get_ready_briefing("daily")
    config = story_lifecycle.load_badges_config()
    in_morning = story_lifecycle.is_morning_deep_window(ref_now, config)
    plan = evaluate_pending_alerts(
        ready,
        prior_state,
        is_morning_window=in_morning,
        force_morning=force_morning,
    )
    app_url = public_app_url(env_override)
    tg_token = _cfg("TELEGRAM_BOT_TOKEN", env_override)
    tg_chat = _cfg("TELEGRAM_CHAT_ID", env_override)

    report = {
        "morning_scheduled": plan["send_morning"],
        "crisis_scheduled": plan["send_crisis"],
        "dry_run": dry_run,
        "telegram_morning": None,
        "telegram_crisis": None,
        "email_morning": None,
        "next_state": plan["next_state"],
    }

    if plan["send_morning"]:
        tg_msg = format_telegram_morning_digest(ready, app_url=app_url)
        report["morning_preview"] = tg_msg
        if not dry_run:
            report["telegram_morning"] = send_telegram_html(tg_msg, tg_token, tg_chat, opener=telegram_opener)
            report["email_morning"] = send_smtp_digest(ready, app_url, env_override=env_override, smtp_factory=smtp_factory)

    if plan["send_crisis"]:
        crisis_msg = format_telegram_crisis_alert(plan["new_firs"], plan["new_breaking"], app_url=app_url)
        report["crisis_preview"] = crisis_msg
        if not dry_run:
            report["telegram_crisis"] = send_telegram_html(crisis_msg, tg_token, tg_chat, opener=telegram_opener)

    return report
