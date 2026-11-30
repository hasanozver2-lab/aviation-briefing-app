"""Tests for Phase 3: UK DfT activation, SEC EDGAR 8-K official submissions adapter, and KAP/SEC alert publisher mapping."""

from datetime import datetime, timedelta, timezone

from api import _sec_edgar, alert_feeds, source_catalog

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
CUTOFF = NOW - timedelta(hours=48)


def test_sec_edgar_skips_cleanly_without_configured_contact_ua():
    articles, reports = _sec_edgar.collect("", CUTOFF)
    assert articles == [] and reports == {}
    assert _sec_edgar.is_configured("NoEmailHere") is False
    assert _sec_edgar.is_configured("AviationBriefingBot research@example.org") is True


def test_sec_edgar_parses_material_8k_and_ignores_old_or_non_8k():
    payload = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "8-K"],
                "filingDate": ["2026-11-30", "2026-11-30", "2026-10-01"],
                "acceptanceDateTime": ["2026-11-30T11:15:00.000Z", "2026-11-30T11:00:00.000Z", "2026-10-01T12:00:00.000Z"],
                "accessionNumber": ["0000027904-26-000045", "0000027904-26-000044", "0000027904-26-000010"],
                "primaryDocument": ["dal-20261130x8k.htm", "dal-10q.htm", "old.htm"],
                "items": [["2.02", "7.01"], [], ["8.01"]],
            }
        }
    }
    issuer = _sec_edgar.TRACKED_ISSUERS[0]  # Delta Air Lines
    items = _sec_edgar.parse_issuer_submissions(payload, issuer, CUTOFF)
    assert len(items) == 1
    art = items[0]
    assert "Delta Air Lines (DAL) files Form 8-K" in art["title"]
    assert "Results of Operations" in art["title"]
    assert art["official"] is True
    assert art["tier"] == 1
    assert art["source_type"] == "exchange"
    assert art["link"] == "https://www.sec.gov/Archives/edgar/data/27904/000002790426000045/dal-20261130x8k.htm"


def test_uk_dft_is_active_and_kap_sec_publishers_resolve():
    rows = {r["name"]: r for r in source_catalog.read_rows()}
    assert rows["UK Department for Transport"]["active"] == "1"
    assert rows["UK Department for Transport"]["status"] == "active"
    assert alert_feeds.publisher_name("https://www.kap.org.tr/tr/Bildirim/12345") == "KAP (Kamuyu Aydınlatma Platformu)"
    assert alert_feeds.publisher_name("https://www.sec.gov/Archives/edgar/data/27904/x.htm") == "SEC EDGAR"
