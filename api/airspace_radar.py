"""Airspace & Conflict Zones Radar (EASA CZIB / Conflict Zone Bulletins).

Tracks active conflict zone information bulletins, affected FIRs (Flight Information Regions),
and military/geopolitical airspace closures relevant to civil airlines (THY, Pegasus, global carriers).
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path

try:
    from . import _eurocontrol_traffic, _fir_detour
except ImportError:
    import _eurocontrol_traffic
    import _fir_detour

FEED_URL = "https://www.easa.europa.eu/en/domains/air-operations/czibs/feed.xml"
CZIB_PORTAL_URL = "https://www.easa.europa.eu/en/domains/air-operations/czibs"

# Map canvas dimensions for SVG projection (Equirectangular)
MAP_CANVAS_WIDTH = 1000.0
MAP_CANVAS_HEIGHT = 500.0


def geo_to_svg(lat, lon):
    """Convert latitude/longitude to SVG x,y on a 1000x500 equirectangular canvas."""
    x = (lon + 180.0) * (MAP_CANVAS_WIDTH / 360.0)
    y = (90.0 - lat) * (MAP_CANVAS_HEIGHT / 180.0)
    return round(x, 1), round(y, 1)


KNOWN_FIR_REGIONS = {
    "iran": {
        "id": "iran",
        "fir": "OIIX (Tehran)",
        "country_tr": "İran",
        "lat": 32.42,
        "lon": 53.68,
        "radius_km": 650,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Tehran (OIIX) tüm irtifalar ve uçuş seviyeleri.",
        "restriction_en": "FIR Tehran (OIIX), all altitudes and flight levels.",
        "summary_tr": "Askeri çatışma ve hava savunma füzesi riski nedeniyle sivil uçuşlara kapalıdır.",
        "summary_en": "High risk of military confrontation and air defence system misidentification.",
    },
    "lebanon": {
        "id": "lebanon",
        "fir": "OLBB (Beirut)",
        "country_tr": "Lübnan",
        "lat": 33.85,
        "lon": 35.86,
        "radius_km": 120,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 YÜKSEK RİSK",
        "risk_badge_en": "🔴 HIGH RISK",
        "restriction_tr": "FIR Beirut (OLBB) tüm irtifalar; Beyrut iniş/kalkış risk değerlendirmesi.",
        "restriction_en": "FIR Beirut (OLBB), all altitudes; heightened risk during approach.",
        "summary_tr": "İsrail ve Lübnan arasındaki hava saldırıları ve füze trafiği nedeniyle uçuşlar kısıtlıdır.",
        "summary_en": "Airstrikes and cross-border missile activity pose high risk to civil flights.",
    },
    "israel": {
        "id": "israel",
        "fir": "LLLL (Tel Aviv)",
        "country_tr": "İsrail",
        "lat": 31.04,
        "lon": 34.85,
        "radius_km": 180,
        "risk_level": "HIGH_RISK",
        "risk_badge": "🟠 ASKERİ RİSK",
        "risk_badge_en": "🟠 MILITARY RISK",
        "restriction_tr": "FIR Tel Aviv (LLLL) füze/İHA tehdidi ve sıkı rota kontrolü.",
        "restriction_en": "FIR Tel Aviv (LLLL) active rocket/drone interception zone.",
        "summary_tr": "Hava savunma sistemleri devrede; rotalar ve operasyonlar anlık NOTAM'lara tabidir.",
        "summary_en": "Air defence systems active; commercial operations subject to rapid NOTAM closures.",
    },
    "iraq": {
        "id": "iraq",
        "fir": "ORBB (Baghdad)",
        "country_tr": "Irak",
        "lat": 33.22,
        "lon": 43.68,
        "radius_km": 420,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 İRTİFA KISITI",
        "risk_badge_en": "🟠 ALTITUDE LIMIT",
        "restriction_tr": "FIR Baghdad (ORBB) FL320 altı yasak; sadece yüksek transit koridoru.",
        "restriction_en": "FIR Baghdad (ORBB) prohibited below FL320; transit corridor only.",
        "summary_tr": "Bölgesel füze/İHA geçiş rotası; FL320 altı operasyonlar tavsiye edilmemektedir.",
        "summary_en": "Transit corridor for regional drone/missile activity; avoid below FL320.",
    },
    "persian gulf": {
        "id": "persian-gulf",
        "fir": "OMAE / OOMM / OBBB",
        "country_tr": "Basra Körfezi & Umman Denizi",
        "lat": 26.50,
        "lon": 54.50,
        "radius_km": 360,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 DİKKAT / GPS UYARISI",
        "risk_badge_en": "🟡 CAUTION / GPS ALERT",
        "restriction_tr": "Hürmüz Boğazı ve Basra Körfezi hava koridorları; yoğun GPS karıştırma.",
        "restriction_en": "Strait of Hormuz and Persian Gulf corridors; severe GPS/GNSS spoofing.",
        "summary_tr": "Bölgede yoğun elektronik harp (GPS spoofing/jamming) ve askeri teyakkuz bulunmaktadır.",
        "summary_en": "Widespread GNSS spoofing and jamming; heightened regional military readiness.",
    },
    "saudi arabia": {
        "id": "saudi-arabia",
        "fir": "OEJD (Jeddah)",
        "country_tr": "Suudi Arabistan",
        "lat": 18.20,
        "lon": 43.50,
        "radius_km": 400,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 DİKKAT / GÜNEY SINIRI",
        "risk_badge_en": "🟡 CAUTION / SOUTHERN BORDER",
        "restriction_tr": "Yemen sınırı ve Kızıldeniz FIR hattında dikkatli seyir.",
        "restriction_en": "Vigilance along Yemen border and southern Red Sea airway segments.",
        "summary_tr": "Yemen kaynaklı İHA/füze tehditleri nedeniyle güney koridorlarında teyakkuz tavsiye edilir.",
        "summary_en": "Heightened vigilance advised for southern border airways and Red Sea routes.",
    },
    "jordan": {
        "id": "jordan",
        "fir": "OJAC (Amman)",
        "country_tr": "Ürdün",
        "lat": 31.24,
        "lon": 36.51,
        "radius_km": 180,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 TEYAKKUZ",
        "risk_badge_en": "🟡 VIGILANCE",
        "restriction_tr": "FIR Amman (OJAC) doğu ve güney sınır rotaları.",
        "restriction_en": "FIR Amman (OJAC) eastern and southern boundary segments.",
        "summary_tr": "Bölgesel füze engelleme tatbikatları ve anlık hava sahası geçici kapanma riski.",
        "summary_en": "Risk of rapid airspace closure during regional missile interception events.",
    },
    "ukraine": {
        "id": "ukraine",
        "fir": "UKBV / UKDV / UKLV / UKOV / UKFV",
        "country_tr": "Ukrayna",
        "lat": 48.38,
        "lon": 31.17,
        "radius_km": 550,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "Ukrayna tüm hava sahası sivil uçuşlara tamamen kapalıdır.",
        "restriction_en": "All Ukrainian airspace strictly closed to civil aviation.",
        "summary_tr": "Aktif askeri çatışma ve yoğun hava savunma sistemleri nedeniyle tamamen kapalıdır.",
        "summary_en": "Active war zone with anti-aircraft warfare systems deployed.",
    },
    "russian federation": {
        "id": "russia-south",
        "fir": "URRV (Rostov) / UUWV (southern Moscow)",
        "country_tr": "Rusya (Güney Sınırı)",
        "lat": 47.24,
        "lon": 39.70,
        "radius_km": 420,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "Ukrayna sınırına 100 NM mesafe ve Rostov FIR batısı.",
        "restriction_en": "Within 100 NM of Ukrainian border and western Rostov FIR.",
        "summary_tr": "İHA saldırıları ve askeri operasyonlar nedeniyle sınır FIR'ları sivil uçuşa kapalıdır.",
        "summary_en": "Border airspace closed due to drone operations and military conflict.",
    },
    "yemen": {
        "id": "yemen",
        "fir": "OYSC (Sana'a)",
        "country_tr": "Yemen & Kızıldeniz",
        "lat": 15.55,
        "lon": 48.52,
        "radius_km": 480,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Sana'a (OYSC) tüm irtifalar ve güney Kızıldeniz sahası.",
        "restriction_en": "FIR Sana'a (OYSC), all altitudes and southern Red Sea airspace.",
        "summary_tr": "Askeri operasyonlar ve gemilere yönelik balistik füze saldırıları riski.",
        "summary_en": "Armed conflict and anti-ship missile activity pose severe risk.",
    },
    "syria": {
        "id": "syria",
        "fir": "OSTT (Damascus)",
        "country_tr": "Suriye",
        "lat": 34.80,
        "lon": 38.99,
        "radius_km": 280,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Damascus (OSTT) tüm irtifalar.",
        "restriction_en": "FIR Damascus (OSTT), all altitudes.",
        "summary_tr": "Süregelen askeri harekatlar ve hava saldırıları nedeniyle sivil uçuşa kapalıdır.",
        "summary_en": "High risk of military conflict and air defence activity.",
    },
    "south sudan": {
        "id": "south-sudan",
        "fir": "HSSJ (Juba)",
        "country_tr": "Güney Sudan",
        "country_en": "South Sudan",
        "lat": 6.87,
        "lon": 31.30,
        "radius_km": 380,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL260 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL260 PROHIBITED",
        "restriction_tr": "FIR Juba (HSSJ) FL260 altı sivil operasyon önerilmez.",
        "restriction_en": "FIR Juba (HSSJ) operations below FL260 not recommended.",
        "summary_tr": "Silahlı gruplar ve hafif uçaksavar/MANPADS tehdidi nedeniyle alçak irtifa uçuşları yüksek risklidir.",
        "summary_en": "Heightened risk from anti-aircraft weaponry and militia activity at lower altitudes.",
    },
    "sudan": {
        "id": "sudan",
        "fir": "HSSS (Khartoum)",
        "country_tr": "Sudan",
        "country_en": "Sudan",
        "lat": 15.50,
        "lon": 32.56,
        "radius_km": 580,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Khartoum (HSSS) tüm irtifalar.",
        "restriction_en": "FIR Khartoum (HSSS), all altitudes.",
        "summary_tr": "İç çatışma ve havalimanlarının silahlı güçler kontrolünde olması riski.",
        "summary_en": "Civil conflict and active fighting around international airports.",
    },
    "libya": {
        "id": "libya",
        "fir": "HLLL (Tripoli)",
        "country_tr": "Libya",
        "country_en": "Libya",
        "lat": 26.33,
        "lon": 17.23,
        "radius_km": 580,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Tripoli (HLLL) tüm irtifalar.",
        "restriction_en": "FIR Tripoli (HLLL), all altitudes.",
        "summary_tr": "Silahlı çatışmalar ve hava savunma silahları riski nedeniyle operasyon önerilmez.",
        "summary_en": "Threat from anti-aircraft weaponry and armed militias.",
    },
    "somalia": {
        "id": "somalia",
        "fir": "HCSM (Mogadishu)",
        "country_tr": "Somali",
        "country_en": "Somalia",
        "lat": 5.15,
        "lon": 46.20,
        "radius_km": 480,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL260 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL260 PROHIBITED",
        "restriction_tr": "FIR Mogadishu (HCSM) FL260 altı riskli.",
        "restriction_en": "FIR Mogadishu (HCSM) do not operate below FL260.",
        "summary_tr": "MANPADS ve hafif uçaksavar silahları riski nedeniyle FL260 üzerinde transit önerilir.",
        "summary_en": "Risk of MANPADS weaponry; maintain cruising level above FL260.",
    },
    "afghanistan": {
        "id": "afghanistan",
        "fir": "OAKX (Kabul)",
        "country_tr": "Afganistan",
        "country_en": "Afghanistan",
        "lat": 33.94,
        "lon": 67.71,
        "radius_km": 450,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 KONTROLSÜZ / YÜKSEK RİSK",
        "risk_badge_en": "🔴 UNCONTROLLED / DO NOT OPERATE",
        "restriction_tr": "FIR Kabul (OAKX) alçak/orta irtifalar kapalı; yalnız belirlenmiş yüksek transit koridorları (FL320+).",
        "restriction_en": "FIR Kabul (OAKX) uncontrolled airspace; restricted to designated high-altitude contingency routes (FL320+).",
        "summary_tr": "Sivil hava trafik kontrol (ATC) eksikliği ve yerden havaya silah tehdidi nedeniyle standart sivil operasyonlara kapalıdır.",
        "summary_en": "Lack of certified civil ATC services and persistent surface-to-air weapon threat.",
    },
    "north korea": {
        "id": "north-korea",
        "fir": "ZKKP (Pyongyang)",
        "country_tr": "Kuzey Kore",
        "country_en": "North Korea",
        "lat": 40.34,
        "lon": 127.51,
        "radius_km": 360,
        "risk_level": "DO_NOT_OPERATE",
        "risk_badge": "🔴 UÇUŞA KAPALI",
        "risk_badge_en": "🔴 DO NOT OPERATE",
        "restriction_tr": "FIR Pyongyang (ZKKP) tüm irtifalar.",
        "restriction_en": "FIR Pyongyang (ZKKP), all altitudes.",
        "summary_tr": "Önceden NOTAM yayımlanmaksızın gerçekleştirilen balistik füze ve roket denemeleri nedeniyle sivil uçuşlara kapalıdır.",
        "summary_en": "Unannounced ballistic missile launches without prior NOTAM coordination pose extreme hazard.",
    },
    "egypt": {
        "id": "egypt-sinai",
        "fir": "HECC (Cairo, northern Sinai)",
        "country_tr": "Mısır (Kuzey Sina)",
        "country_en": "Egypt (North Sinai)",
        "lat": 30.60,
        "lon": 33.62,
        "radius_km": 170,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL260 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL260 PROHIBITED",
        "restriction_tr": "HECC FIR Kuzey Sina bölgesi FL260 altı sivil uçuşlara kapalı.",
        "restriction_en": "North Sinai sector of Cairo FIR (HECC) prohibited below FL260.",
        "summary_tr": "Kuzey Sina yarımadasındaki güvenlik operasyonları ve uçaksavar silah riski nedeniyle alçak irtifa geçişleri kısıtlıdır.",
        "summary_en": "Security operations and anti-aircraft weapon risks in the North Sinai Governorate.",
    },
    "ethiopia": {
        "id": "ethiopia-tigray",
        "fir": "HAAA (Addis Ababa, north)",
        "country_tr": "Etiyopya (Tigray)",
        "country_en": "Ethiopia (Tigray)",
        "lat": 13.80,
        "lon": 38.90,
        "radius_km": 240,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL290 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL290 PROHIBITED",
        "restriction_tr": "HAAA FIR kuzey (Tigray/Amhara) hava koridorlarında FL290 altı kısıtlı.",
        "restriction_en": "Northern Addis Ababa FIR (HAAA) Tigray/Amhara sectors restricted below FL290.",
        "summary_tr": "Bölgesel silahlı çatışma kalıntıları ve hava savunma sistemleri nedeniyle yüksek irtifa geçiş şartı uygulanmaktadır.",
        "summary_en": "Regional armed tensions require high-altitude overflight procedures above FL290.",
    },
    "mali": {
        "id": "mali",
        "fir": "GAGO / GOOO (Bamako, north and east)",
        "country_tr": "Mali",
        "country_en": "Mali",
        "lat": 17.57,
        "lon": -4.00,
        "radius_km": 480,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL260 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL260 PROHIBITED",
        "restriction_tr": "Mali hava sahası kuzey ve orta kesimlerinde FL260 altı operasyon önerilmez.",
        "restriction_en": "Operations below FL260 across northern and central Mali not recommended.",
        "summary_tr": "Silahlı grupların MANPADS/uçaksavar kapasitesi ve askeri hava harekatları nedeniyle alçak irtifa riski yüksektir.",
        "summary_en": "Active militant groups with MANPADS capability and ongoing military air operations.",
    },
    "pakistan": {
        "id": "pakistan-west",
        "fir": "OPKR / OPLR (Karachi & Lahore)",
        "country_tr": "Pakistan (Belucistan & KP)",
        "country_en": "Pakistan (Baluchistan & KP)",
        "lat": 30.38,
        "lon": 68.50,
        "radius_km": 350,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL260 ALTI RİSKLİ",
        "risk_badge_en": "🟠 AVOID BELOW FL260",
        "restriction_tr": "Belucistan ve Hayber Pahtunhva eyaletleri üzerinde FL260 altı uçuş önerilmez.",
        "restriction_en": "Avoid operations below FL260 over Baluchistan and Khyber Pakhtunkhwa provinces.",
        "summary_tr": "Sınır bölgelerindeki silahlı saldırılar ve taşınabilir hava savunma riski nedeniyle yüksek irtifa koridorları kullanılmalıdır.",
        "summary_en": "Militant activity in western border provinces poses low-altitude risk to civil aircraft.",
    },
    "kenya": {
        "id": "kenya-east",
        "fir": "HKNA (Nairobi, eastern border)",
        "country_tr": "Kenya (Doğu Sınırı)",
        "country_en": "Kenya (Eastern Border)",
        "lat": 1.50,
        "lon": 40.30,
        "radius_km": 220,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 DOĞU SINIRI DİKKAT",
        "risk_badge_en": "🟡 EASTERN BORDER CAUTION",
        "restriction_tr": "Somali sınırına yakın doğu HKNA FIR sektörlerinde FL260 altı dikkatli seyir.",
        "restriction_en": "Heightened caution below FL260 in eastern HKNA FIR bordering Somalia.",
        "summary_tr": "Somali sınır hattındaki silahlı unsurlar nedeniyle alçak irtifa ve bölgesel meydan operasyonlarında teyakkuz önerilir.",
        "summary_en": "Cross-border militant threat along the Somali frontier affects low-level operations.",
    },
    "venezuela": {
        "id": "venezuela",
        "fir": "SVZM (Maiquetía)",
        "country_tr": "Venezuela",
        "country_en": "Venezuela",
        "lat": 7.50,
        "lon": -66.10,
        "radius_km": 440,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 ASKERİ / HAVA SAVUNMA UYARISI",
        "risk_badge_en": "🟡 AIR DEFENCE / GNSS CAUTION",
        "restriction_tr": "SVZM (Maiquetía) ve komşu sınır hava sahalarında askeri teyakkuz ve seyir uyarısı.",
        "restriction_en": "Maiquetia FIR (SVZM) and adjacent border sectors under heightened military readiness.",
        "summary_tr": "Hava savunma konuşlanmaları ve bölgesel askeri gerilim nedeniyle sivil uçuşlarda sıkı NOTAM ve rota takibi gereklidir.",
        "summary_en": "Heightened air-defence posture and regional tensions require strict NOTAM monitoring.",
    },
    "haiti": {
        "id": "haiti",
        "fir": "MTEG (Port-au-Prince)",
        "country_tr": "Haiti",
        "country_en": "Haiti",
        "lat": 18.97,
        "lon": -72.29,
        "radius_km": 160,
        "risk_level": "RESTRICTED",
        "risk_badge": "🟠 FL100 ALTI YASAK",
        "risk_badge_en": "🟠 BELOW FL100 PROHIBITED",
        "restriction_tr": "Port-au-Prince (MTPP) yaklaşma ve MTEG FIR alçak irtifalarında silahlı saldırı riski.",
        "restriction_en": "Port-au-Prince approach and MTEG FIR restricted at low altitudes due to small-arms fire.",
        "summary_tr": "Ticari uçaklara yönelik hafif silah ateşi vakaları nedeniyle alçak irtifa operasyonları kısıtlanmıştır.",
        "summary_en": "Small-arms fire incidents targeting commercial aircraft during approach and departure.",
    },
    "niger": {
        "id": "niger",
        "fir": "DRRR (Niamey)",
        "country_tr": "Nijer",
        "country_en": "Niger",
        "lat": 17.60,
        "lon": 8.08,
        "radius_km": 440,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 SAHEL HAVA SAHASI UYARISI",
        "risk_badge_en": "🟡 SAHEL AIRSPACE CAUTION",
        "restriction_tr": "FIR Niamey (DRRR) alçak irtifa ve olası yedek meydan kısıtları.",
        "restriction_en": "FIR Niamey (DRRR) contingency routing and alternate airport limitations.",
        "summary_tr": "Sahel bölgesindeki güvenlik durumu ve hava sahası koordinasyon kısıtları nedeniyle dikkatli planlama önerilir.",
        "summary_en": "Regional security instability and ATC/diversion airport constraints across Sahel corridors.",
    },
    "myanmar": {
        "id": "myanmar",
        "fir": "VYYF (Yangon)",
        "country_tr": "Myanmar",
        "country_en": "Myanmar",
        "lat": 21.91,
        "lon": 95.95,
        "radius_km": 420,
        "risk_level": "CAUTION",
        "risk_badge": "🟡 YÜKSEK İRTİFA TAVSİYESİ",
        "risk_badge_en": "🟡 HIGH ALTITUDE TRANSIT ONLY",
        "restriction_tr": "FIR Yangon (VYYF) iç çatışma bölgeleri üzerinde FL260 üstü transit tavsiye edilir.",
        "restriction_en": "Maintain FL260+ when transiting Yangon FIR (VYYF) conflict sectors.",
        "summary_tr": "Ülke içindeki silahlı çatışmalar nedeniyle transit uçuşların yüksek irtifa koridorlarında kalması tavsiye edilir.",
        "summary_en": "Internal armed conflict poses risk to low-level operations outside major international airways.",
    },
}


def parse_czib_feed(xml_text):
    """Parse EASA CZIB RSS feed into normalized advisory items."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    items = []
    channel = root.find("channel")
    if channel is None:
        return []
    for item in channel.findall("item"):
        title = (item.find("title").text or "").strip() if item.find("title") is not None else ""
        link = (item.find("link").text or "").strip() if item.find("link") is not None else ""
        pub_date = (item.find("pubDate").text or "").strip() if item.find("pubDate") is not None else ""
        description = (item.find("description").text or "").strip() if item.find("description") is not None else ""
        if not title:
            continue
        items.append({"title": title, "link": link, "pub_date": pub_date, "description": description})
    return items


def match_known_region(title):
    """Match advisory title to known FIR / region configuration."""
    clean_title = title.lower()
    for key, data in KNOWN_FIR_REGIONS.items():
        if key in clean_title:
            return key, data
    return None, None


def extract_bulletin_code(url):
    """Extract CZIB-YYYY-NN-Rx identifier from link URL."""
    if not url:
        return ""
    m = re.search(r"(czib-\d{4}-\d{2}-?r?\d*|\d{4}-\d{2}-?r?\d*)", url, re.IGNORECASE)
    return m.group(1).upper() if m else ""


def build_zone_record(feed_item):
    """Build a rich zone record from a feed item and known FIR metadata."""
    title = feed_item.get("title", "")
    link = feed_item.get("link", CZIB_PORTAL_URL)
    pub_date = feed_item.get("pub_date", "")
    description = feed_item.get("description", "")
    valid_until = ""
    m_valid = re.search(r"valid\s+(?:until|through)\s+([0-9]{1,2}\s+[A-Za-z]+\s+[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})", description, re.IGNORECASE)
    if m_valid:
        valid_until = m_valid.group(1)

    key, meta = match_known_region(title)
    if not meta:
        meta = {
            "id": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "regional-zone",
            "fir": "Regional FIR",
            "country_tr": title.replace("Airspace of", "").strip(),
            "lat": 0.0,
            "lon": 0.0,
            "radius_km": 250,
            "risk_level": "WARNING",
            "risk_badge": "🟠 UYARI / CZIB",
            "risk_badge_en": "🟠 WARNING / CZIB",
            "restriction_tr": "EASA CZIB bültenine göre kısıtlı hava sahası.",
            "restriction_en": "Restricted airspace per active EASA bulletin.",
            "summary_tr": "Bölgesel güvenlik riski nedeniyle EASA operasyonel bülteni yürürlüktedir.",
            "summary_en": "Active EASA operational conflict zone advisory in effect.",
        }
    lat = meta.get("lat", 0.0)
    lon = meta.get("lon", 0.0)
    svg_x, svg_y = geo_to_svg(lat, lon) if (lat or lon) else (500.0, 250.0)
    return {
        "id": meta.get("id", re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")),
        "title": title,
        "country": meta.get("country_tr", title),
        "country_tr": meta.get("country_tr", title),
        "country_en": meta.get("country_en", ""),
        "fir": meta.get("fir", "FIR"),
        "lat": lat,
        "lon": lon,
        "svg_x": svg_x,
        "svg_y": svg_y,
        "radius_km": meta.get("radius_km", 250),
        "risk_level": meta.get("risk_level", "WARNING"),
        "risk_badge": meta.get("risk_badge", "🟠 UYARI"),
        "risk_badge_en": meta.get("risk_badge_en", "🟠 WARNING"),
        "restriction_tr": meta.get("restriction_tr", ""),
        "restriction_en": meta.get("restriction_en", ""),
        "summary_tr": meta.get("summary_tr", ""),
        "summary_en": meta.get("summary_en", ""),
        "bulletin_code": extract_bulletin_code(link),
        "published_date": pub_date,
        "valid_until": valid_until,
        "bulletin_description": description,
        "link": link or CZIB_PORTAL_URL,
    }


def fetch_czib_feed(timeout=6, opener=None):
    """Fetch raw XML from EASA CZIB feed or return None on failure."""
    _opener = opener or urllib.request.urlopen
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    req = urllib.request.Request(FEED_URL, headers=headers)
    try:
        with _opener(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None


def get_fallback_zones():
    """Return default high-risk zones if remote feed is unreachable."""
    zones = []
    # Primary critical zones that all airlines monitor
    critical_keys = ["iran", "lebanon", "israel", "iraq", "persian gulf", "ukraine", "russian federation", "yemen", "syria", "sudan"]
    for key in critical_keys:
        meta = KNOWN_FIR_REGIONS[key]
        lat = meta.get("lat", 0.0)
        lon = meta.get("lon", 0.0)
        svg_x, svg_y = geo_to_svg(lat, lon) if (lat or lon) else (500.0, 250.0)
        zones.append({
            "id": meta.get("id", key.replace(" ", "-")),
            "title": f"Airspace of {meta['country_tr']}",
            "country": meta["country_tr"],
            "fir": meta["fir"],
            "lat": lat,
            "lon": lon,
            "svg_x": svg_x,
            "svg_y": svg_y,
            "radius_km": meta.get("radius_km", 250),
            "risk_level": meta["risk_level"],
            "risk_badge": meta["risk_badge"],
            "risk_badge_en": meta["risk_badge_en"],
            "restriction_tr": meta["restriction_tr"],
            "restriction_en": meta["restriction_en"],
            "summary_tr": meta["summary_tr"],
            "summary_en": meta["summary_en"],
            "bulletin_code": "EASA CZIB",
            "published_date": "Active 2026",
            "link": CZIB_PORTAL_URL,
        })
    return zones


def get_global_flight_traffic(now=None):
    """No measured live traffic provider is configured; never manufacture operational counts."""
    return {
        "status": "unavailable",
        "updated_at": None,
        "is_estimate": False,
        "data_type": "unavailable",
        "daily_commercial_flights": None,
        "active_airborne_now": None,
        "regions": [],
        "reason_en": "No verified live flight-traffic feed is connected. No flight counts are estimated.",
        "reason_tr": "Doğrulanmış canlı uçuş trafiği beslemesi bağlı değil. Uçuş sayısı tahmini gösterilmiyor.",
    }


def load_radar(xml_text=None, opener=None, timeout=6, now=None, traffic_fetcher=None):
    """Return the complete Airspace & Conflict Zone Radar data structure."""
    raw_xml = xml_text if xml_text is not None else fetch_czib_feed(timeout=timeout, opener=opener)
    feed_items = parse_czib_feed(raw_xml) if raw_xml else []
    
    is_live = bool(feed_items)
    if is_live:
        seen_keys = set()
        zones = []
        for item in feed_items:
            key, _ = match_known_region(item.get("title", ""))
            dedup_key = key or item.get("title", "").lower()
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            zones.append(build_zone_record(item))
    else:
        zones = get_fallback_zones()

    # Sort so DO_NOT_OPERATE comes first, then HIGH_RISK, RESTRICTED, CAUTION
    priority = {"DO_NOT_OPERATE": 0, "HIGH_RISK": 1, "RESTRICTED": 2, "WARNING": 3, "CAUTION": 4}
    zones.sort(key=lambda z: priority.get(z.get("risk_level"), 9))

    do_not_operate_count = sum(1 for z in zones if z.get("risk_level") == "DO_NOT_OPERATE")
    restricted_count = sum(1 for z in zones if z.get("risk_level") in ("HIGH_RISK", "RESTRICTED", "WARNING"))
    caution_count = sum(1 for z in zones if z.get("risk_level") == "CAUTION")

    updated_time = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if updated_time.tzinfo is None:
        updated_time = updated_time.replace(tzinfo=timezone.utc)

    global_traffic = None
    if traffic_fetcher is not None:
        global_traffic = _eurocontrol_traffic.fetch_eurocontrol_traffic(now=updated_time, fetcher=traffic_fetcher)
    elif xml_text is None and opener is None:
        global_traffic = _eurocontrol_traffic.fetch_eurocontrol_traffic(now=updated_time)
    if not global_traffic:
        global_traffic = get_global_flight_traffic(now=updated_time)

    feed_warning_tr = None if is_live else "Canlı EASA akışına ulaşılamadı. Son doğrulanmış hava sahası bültenleri (arşiv) gösteriliyor."
    feed_warning_en = None if is_live else "Real-time EASA CZIB feed currently unreachable. Displaying verified baseline conflict zones."

    headline_alert_tr = (
        f"🚨 {do_not_operate_count} Hava Sahası Sivil Uçuşa Kapalı / Yüksek Riskli"
        if is_live
        else f"⚠️ [Arşiv] {do_not_operate_count} Hava Sahası Bilgisi (EASA Akışı Çevrimdışı)"
    )
    headline_alert_en = (
        f"🚨 {do_not_operate_count} Airspaces Under Do-Not-Operate / High Risk Advisory"
        if is_live
        else f"⚠️ [Baseline] {do_not_operate_count} Airspaces Monitored (Live Feed Offline)"
    )

    return {
        "status": "ok",
        "feed_status": "live" if is_live else "offline_fallback",
        "is_fallback": not is_live,
        "feed_warning_tr": feed_warning_tr,
        "feed_warning_en": feed_warning_en,
        "updated_at": updated_time.isoformat(timespec="seconds"),
        "source": "EASA Conflict Zone Information Bulletins (CZIB)",
        "source_url": CZIB_PORTAL_URL,
        "total_active_zones": len(zones),
        "do_not_operate_count": do_not_operate_count,
        "restricted_count": restricted_count,
        "caution_count": caution_count,
        "headline_alert_tr": headline_alert_tr,
        "headline_alert_en": headline_alert_en,
        "global_traffic": global_traffic,
        "zones": zones,
    }


ZONE_STORY_KEYWORDS = {
    "iran": ("iran", "tehran", "tahran"),
    "lebanon": ("lebanon", "beirut", "lübnan", "beyrut"),
    "israel": ("israel", "tel aviv", "ben gurion", "israil"),
    "iraq": ("iraq", "baghdad", "erbil", "ırak", "bağdat"),
    "persian-gulf": ("persian gulf", "strait of hormuz", "gulf of oman", "hürmüz", "basra körfezi"),
    "saudi-arabia": ("saudi arabia", "riyadh", "jeddah", "suudi", "riyad", "cidde"),
    "jordan": ("jordan", "amman", "ürdün"),
    "ukraine": ("ukraine", "kyiv", "ukrayna", "kiev"),
    "russia-south": ("russia", "moscow", "rostov", "rusya", "moskova"),
    "yemen": ("yemen", "houthi", "red sea", "sanaa", "kızıldeniz", "husi"),
    "syria": ("syria", "damascus", "aleppo", "suriye", "şam", "halep"),
    "sudan": ("sudan", "khartoum", "hartum"),
    "south-sudan": ("south sudan", "juba", "güney sudan"),
    "libya": ("libya", "tripoli", "benghazi", "trablus"),
    "somalia": ("somalia", "mogadishu", "somali"),
    "afghanistan": ("afghanistan", "kabul", "afganistan", "kabil"),
    "north-korea": ("north korea", "pyongyang", "kuzey kore"),
    "pakistan-west": ("pakistan", "karachi", "lahore", "belucistan"),
    "venezuela": ("venezuela", "caracas", "maiquetia"),
    "mali": ("mali", "bamako"),
    "ethiopia-tigray": ("tigray",),
    "egypt-sinai": ("sinai", "sina"),
    "haiti": ("haiti", "port-au-prince"),
}


COUNTRY_EN_FALLBACK = {
    "İran": "Iran",
    "Lübnan": "Lebanon",
    "İsrail": "Israel",
    "Irak": "Iraq",
    "Basra Körfezi & Umman Denizi": "Persian Gulf & Gulf of Oman",
    "Suudi Arabistan": "Saudi Arabia",
    "Ürdün": "Jordan",
    "Ukrayna": "Ukraine",
    "Rusya (Güney Sınırı)": "Russia (Southern Border)",
    "Yemen & Kızıldeniz": "Yemen & Red Sea",
    "Suriye": "Syria",
    "Sudan": "Sudan",
    "Libya": "Libya",
    "Somali": "Somalia",
}


def present_radar(radar, now=None, stories=None, market=None):
    """Upgrade archived zones with latest FIR coordinates/metadata and attach live geopolitical briefing signals."""
    if not isinstance(radar, dict):
        return radar
    traffic = radar.get("global_traffic") or {}
    if not traffic or traffic.get("is_estimate") or traffic.get("data_type") == "modelled_estimate":
        radar["global_traffic"] = get_global_flight_traffic(now=now)
    elif traffic.get("data_type") == "measured_official" and traffic.get("as_of"):
        ref_now = now if isinstance(now, datetime) else datetime.now(timezone.utc)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=timezone.utc)
        try:
            age_days = max(0, (ref_now.date() - date.fromisoformat(str(traffic["as_of"]))).days)
            traffic = dict(traffic)
            traffic["age_days"] = age_days
            traffic["is_stale"] = age_days > _eurocontrol_traffic.STALE_AFTER_DAYS
            radar["global_traffic"] = traffic
        except ValueError:
            radar["global_traffic"] = get_global_flight_traffic(now=now)

    zones = radar.get("zones") or []
    for z in zones:
        _, meta = match_known_region(z.get("title", "") or z.get("country", ""))
        if meta and (not z.get("lat") or z.get("fir") == "Regional FIR" or z.get("id") != meta.get("id")):
            lat, lon = meta.get("lat", 0.0), meta.get("lon", 0.0)
            sx, sy = geo_to_svg(lat, lon) if (lat or lon) else (500.0, 250.0)
            z.update({
                "id": meta["id"],
                "country": meta["country_tr"],
                "country_tr": meta["country_tr"],
                "country_en": meta.get("country_en", ""),
                "fir": meta["fir"],
                "lat": lat,
                "lon": lon,
                "svg_x": sx,
                "svg_y": sy,
                "radius_km": meta.get("radius_km", 250),
                "risk_level": meta["risk_level"],
                "risk_badge": meta["risk_badge"],
                "risk_badge_en": meta["risk_badge_en"],
                "restriction_tr": meta["restriction_tr"],
                "restriction_en": meta["restriction_en"],
                "summary_tr": meta["summary_tr"],
                "summary_en": meta["summary_en"],
            })
        elif not z.get("svg_x") or not z.get("svg_y"):
            sx, sy = geo_to_svg(z.get("lat", 0.0), z.get("lon", 0.0))
            z["svg_x"], z["svg_y"] = sx, sy

        en_country = z.get("country_en") or COUNTRY_EN_FALLBACK.get(z.get("country_tr") or z.get("country", ""))
        if en_country:
            z["country"] = en_country
            z["country_en"] = en_country
        if z.get("risk_badge_en"):
            z["risk_badge"] = z["risk_badge_en"]
        if z.get("restriction_en"):
            z["restriction"] = z["restriction_en"]
        if z.get("summary_en"):
            z["summary"] = z["summary_en"]

        # Attach live geopolitical / security stories affecting this airspace
        kw_list = ZONE_STORY_KEYWORDS.get(z.get("id", ""), ())
        matched_signals = []
        if kw_list and stories:
            for s in stories:
                if not isinstance(s, dict) or s.get("is_strategic_report"):
                    continue
                if s.get("event_type") not in {"geopolitics_airspace", "operations_disruption", "safety_incident"}:
                    continue
                orig = s.get("original_source") or {}
                haystack = f"{s.get('headline', '')} {orig.get('title', '')} {s.get('lead', '')}".lower()
                if any(kw in haystack for kw in kw_list):
                    matched_signals.append({
                        "headline": s.get("headline") or orig.get("title", ""),
                        "source": orig.get("source_name", ""),
                        "url": orig.get("url", ""),
                    })
                    if len(matched_signals) >= 2:
                        break
        z["live_signals"] = matched_signals

    priority = {"DO_NOT_OPERATE": 0, "HIGH_RISK": 1, "RESTRICTED": 2, "WARNING": 3, "CAUTION": 4}
    zones.sort(key=lambda z: priority.get(z.get("risk_level"), 9))
    radar["do_not_operate_count"] = sum(1 for z in zones if z.get("risk_level") == "DO_NOT_OPERATE")
    radar["restricted_count"] = sum(1 for z in zones if z.get("risk_level") in ("HIGH_RISK", "RESTRICTED", "WARNING"))
    radar["caution_count"] = sum(1 for z in zones if z.get("risk_level") == "CAUTION")
    radar["corridor_impacts"] = _fir_detour.build_corridor_impacts(zones, market=market)
    return radar
