"""Official SEC EDGAR 8-K submissions collector (`data.sec.gov/submissions/`).

Complies strictly with SEC Fair Access rules:
- Only executes when `SEC_USER_AGENT` environment variable is explicitly configured with a contact address (`@`).
- Never hardcodes an email address or spoofs browser headers.
- Paces requests politely (`>= 0.22s` gap, well under SEC's 10 req/s ceiling).
- Extracts material 8-K filings (earnings, fleet/commercial agreements, leadership, Reg FD) within the collection window.
"""

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

try:
    from . import language
except ImportError:
    import language

ENV_NAME = "SEC_USER_AGENT"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_no_nodash}/{primary_doc}"
REQUEST_GAP_SECONDS = 0.22

ITEM_LABELS = {
    "1.01": "Material Definitive Agreement",
    "1.02": "Termination of Material Agreement",
    "2.01": "Acquisition or Disposition of Assets",
    "2.02": "Results of Operations and Financial Condition",
    "2.03": "Direct Financial Obligation / Financing",
    "2.05": "Exit or Restructuring Activities",
    "2.06": "Material Impairments",
    "5.02": "Executive Officer / Director Change",
    "7.01": "Regulation FD Disclosure",
    "8.01": "Other Material Events",
}

TRACKED_ISSUERS = (
    {"name": "SEC EDGAR 8-K Delta Air Lines", "entity": "Delta Air Lines", "code": "DAL", "cik": "0000027904", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K United Airlines Holdings", "entity": "United Airlines Holdings", "code": "UAL", "cik": "0000100517", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K American Airlines Group", "entity": "American Airlines Group", "code": "AAL", "cik": "0000006201", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K Southwest Airlines", "entity": "Southwest Airlines", "code": "LUV", "cik": "0000092380", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K Alaska Air Group", "entity": "Alaska Air Group", "code": "ALK", "cik": "0000766421", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K JetBlue Airways", "entity": "JetBlue Airways", "code": "JBLU", "cik": "0001158463", "source_type": "exchange"},
    {"name": "SEC EDGAR 8-K Boeing", "entity": "Boeing", "code": "BA", "cik": "0000012927", "source_type": "exchange"},
)


def is_configured(sec_user_agent):
    ua = str(sec_user_agent or "").strip()
    return len(ua) >= 10 and "@" in ua and "." in ua.split("@", 1)[-1]


def _parse_filing_datetime(filing_date_str, acceptance_dt_str=""):
    if acceptance_dt_str:
        try:
            dt = datetime.fromisoformat(str(acceptance_dt_str).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    if filing_date_str:
        try:
            d = datetime.strptime(str(filing_date_str).strip()[:10], "%Y-%m-%d")
            return d.replace(hour=12, minute=0, tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def parse_issuer_submissions(payload, issuer, cutoff):
    """Extract recent 8-K filings from one SEC submissions JSON payload."""
    recent = ((payload or {}).get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    accepts = recent.get("acceptanceDateTime") or []
    accessions = recent.get("accessionNumber") or []
    docs = recent.get("primaryDocument") or []
    items_col = recent.get("items") or []

    cik_padded = str(issuer["cik"]).zfill(10)
    cik_int = str(int(cik_padded))
    articles = []

    for idx, form in enumerate(forms):
        if str(form).strip().upper() not in {"8-K", "8-K/A"}:
            continue
        f_date = dates[idx] if idx < len(dates) else ""
        a_dt = accepts[idx] if idx < len(accepts) else ""
        published = _parse_filing_datetime(f_date, a_dt)
        if not published or published < cutoff:
            continue

        raw_items = items_col[idx] if idx < len(items_col) else ""
        if isinstance(raw_items, list):
            item_codes = [str(x).strip() for x in raw_items if str(x).strip()]
        else:
            item_codes = [s.strip() for s in str(raw_items).split(",") if s.strip()]

        matched_codes = [code for code in item_codes if code in ITEM_LABELS]
        if item_codes and not matched_codes:
            continue

        acc = str(accessions[idx]).strip() if idx < len(accessions) else ""
        doc = str(docs[idx]).strip() if idx < len(docs) else ""
        if not acc:
            continue
        acc_nodash = acc.replace("-", "")
        link = (
            ARCHIVES_URL.format(cik_int=cik_int, acc_no_nodash=acc_nodash, primary_doc=doc)
            if doc
            else f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/"
        )

        labels = [ITEM_LABELS[c] for c in matched_codes[:2]] or ["Current Report"]
        headline_topic = " / ".join(labels)
        title = f"{issuer['entity']} ({issuer['code']}) files Form {form}: {headline_topic}"
        item_desc = ", ".join(f"Item {c} ({ITEM_LABELS[c]})" for c in matched_codes) if matched_codes else "Form 8-K material disclosure"
        description = (
            f"Official U.S. SEC EDGAR {form} regulatory filing by {issuer['entity']} ({issuer['code']}) "
            f"dated {f_date}: {item_desc}."
        )
        articles.append({
            "title": title,
            "link": link,
            "description": description,
            "article_body": description,
            "source": issuer["name"],
            "language": language.detect_language(title),
            "category_hint": "North American airlines",
            "source_type": "exchange",
            "official": True,
            "airline": issuer["entity"] if issuer["code"] != "BA" else "",
            "airline_code": issuer["code"] if issuer["code"] != "BA" else "",
            "license_required": False,
            "license_status": "public",
            "region": "North America",
            "tier": 1,
            "reliability_weight": 1.0,
            "topics": ["financial", "regulatory"],
            "pub_date": published.strftime("%d %b %H:%M"),
            "timestamp": published.timestamp(),
            "image_url": "",
        })
    return articles


def collect(sec_user_agent, cutoff, fetcher=None, sleep=time.sleep):
    """Collect recent 8-K filings when SEC_USER_AGENT is configured; return (articles, report_by_source)."""
    if not is_configured(sec_user_agent):
        return [], {}

    headers = {
        "User-Agent": str(sec_user_agent).strip(),
        "Accept": "application/json",
    }

    def default_fetch(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    get_json = fetcher or default_fetch
    all_articles = []
    reports = {}
    for index, issuer in enumerate(TRACKED_ISSUERS):
        if index > 0:
            sleep(REQUEST_GAP_SECONDS)
        url = SUBMISSIONS_URL.format(cik=str(issuer["cik"]).zfill(10))
        try:
            payload = get_json(url)
            items = parse_issuer_submissions(payload, issuer, cutoff)
            all_articles.extend(items)
            reports[issuer["name"]] = {"status": "active", "error": "", "articles": len(items)}
        except Exception as exc:
            reports[issuer["name"]] = {"status": "error", "error": type(exc).__name__, "articles": 0}
    return all_articles, reports
