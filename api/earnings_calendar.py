"""Aviation Earnings & Traffic Calendar (Bilanço & Trafik Takvimi).

Self-rolling calendar engine tracking:
1. Monthly traffic & capacity disclosures (THY, Pegasus, DHMİ, Ryanair, Wizz Air, IATA) generated
   automatically for any month/year so the calendar never runs out of upcoming releases.
2. Quarterly & full-year financial results (1Q, 2Q/H1, 3Q/9M, 4Q/FY) across Turkish carriers,
   European airline groups, US majors, and OEMs (Airbus, Boeing).
3. Automatic cross-checking against collected briefing stories to mark reported items verified.
"""

from datetime import date, datetime, timedelta, timezone

MONTHS_TR = {
    1: "Ocak", 2: "Şubat", 3: "Mart", 4: "Nisan", 5: "Mayıs", 6: "Haziran",
    7: "Temmuz", 8: "Ağustos", 9: "Eylül", 10: "Ekim", 11: "Kasım", 12: "Aralık",
}
MONTHS_EN = {
    1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
    7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December",
}

WINDOW_PAST_DAYS = 21
WINDOW_FUTURE_DAYS = 95

ENTITY_EN_MAP = {
    "Türk Hava Yolları": "Turkish Airlines",
    "Pegasus Hava Yolları": "Pegasus Airlines",
    "DHMİ Genel Müdürlüğü": "DHMI Airports Authority",
}

COUNTRY_EN_MAP = {
    "İrlanda": "Ireland",
    "Küresel": "Global",
    "Türkiye": "Türkiye",
    "ABD": "United States",
    "Fransa / Avrupa": "France / Europe",
    "Fransa / Hollanda": "France / Netherlands",
    "İngiltere / İspanya": "UK / Spain",
    "Almanya": "Germany",
    "Birleşik Arap Emirlikleri": "UAE",
    "Singapur": "Singapore",
    "Hindistan": "India",
}

COUNTRY_REGION_MAP = {
    "Ireland": "Europe",
    "Türkiye": "Europe",
    "France / Europe": "Europe",
    "France / Netherlands": "Europe",
    "UK / Spain": "Europe",
    "Germany": "Europe",
    "United States": "Americas",
    "UAE": "Middle East & Gulf",
    "Singapore": "Asia-Pacific",
    "India": "Asia-Pacific",
    "Global": "Global",
}

MONTHLY_TRAFFIC_TEMPLATES = (
    {
        "slug": "ryanair-traffic",
        "day": 3,
        "report_lag_months": 1,
        "entity": "Ryanair Holdings",
        "match_terms": ("ryanair",),
        "ticker": "RYA.L",
        "country": "İrlanda",
        "official_url": "https://investor.ryanair.com",
        "title_tr": "Ryanair {rep_tr} Trafik & Doluluk Verileri",
        "title_en": "Ryanair {rep_en} Traffic & Load Factor Update",
        "watchpoints_tr": "Taşınan yolcu sayısı, koltuk doluluk oranı (load factor) ve Boeing 737 teslimatlarının kapasite büyümesine etkisi.",
        "watchpoints_en": "Monthly guest volume, load factor performance, and 737 fleet capacity growth.",
    },
    {
        "slug": "iata-global-traffic",
        "day": 5,
        "report_lag_months": 2,
        "entity": "IATA (International Air Transport Association)",
        "match_terms": ("iata",),
        "ticker": "IATA",
        "country": "Küresel",
        "official_url": "https://www.iata.org/en/publications/economics/",
        "title_tr": "IATA {rep_tr} Küresel Yolcu & Hava Kargo Piyasa Analizi",
        "title_en": "IATA {rep_en} Global Passenger & Air Cargo Market Analysis",
        "watchpoints_tr": "Küresel RPK (ücretli yolcu km) ve ASK büyümesi, bölgesel doluluk oranları ve hava kargo CTK talep ivmesi.",
        "watchpoints_en": "Global RPK and ASK growth, regional passenger load factors, and air cargo CTK demand velocity.",
    },
    {
        "slug": "thy-traffic",
        "day": 10,
        "report_lag_months": 1,
        "entity": "Türk Hava Yolları",
        "match_terms": ("turkish airlines", "türk hava yolları", "thy"),
        "ticker": "THYAO",
        "country": "Türkiye",
        "official_url": "https://investor.turkishairlines.com",
        "title_tr": "THY {rep_tr} Trafik & Yolcu Taşıma Sonuçları (KAP)",
        "title_en": "Turkish Airlines {rep_en} Traffic & Capacity Figures",
        "watchpoints_tr": "Toplam yolcu sayısı, dıştan dışa transfer (transit) yolcu oranı, AKK (ASK) artışı ve Turkish Cargo taşınan kargo-posta tonajı.",
        "watchpoints_en": "Total passengers carried, international-to-international transfer share, ASK growth, and cargo tonnage.",
    },
    {
        "slug": "pgsus-traffic",
        "day": 11,
        "report_lag_months": 1,
        "entity": "Pegasus Hava Yolları",
        "match_terms": ("pegasus",),
        "ticker": "PGSUS",
        "country": "Türkiye",
        "official_url": "https://www.pegasusyatirimciiliskileri.com",
        "title_tr": "Pegasus {rep_tr} Trafik & Doluluk Verileri (KAP)",
        "title_en": "Pegasus Airlines {rep_en} Traffic & Load Factor Report",
        "watchpoints_tr": "Dış hat ve iç hat misafir dağılımı, koltuk doluluk oranı ve A321neo teslimatlarıyla büyüyen dış hat kapasitesi.",
        "watchpoints_en": "International vs domestic guest split, passenger load factor, and A321neo-driven capacity expansion.",
    },
    {
        "slug": "dhmi-traffic",
        "day": 12,
        "report_lag_months": 1,
        "entity": "DHMİ Genel Müdürlüğü",
        "match_terms": ("dhmi", "dhmi genel", "istanbul havalimanı", "istanbul airport"),
        "ticker": "DHMİ",
        "country": "Türkiye",
        "official_url": "https://www.dhmi.gov.tr",
        "title_tr": "DHMİ Türkiye Geneli Havalimanları {rep_tr} Yolcu & Uçak İstatistikleri",
        "title_en": "DHMI Turkish Airports {rep_en} Passenger & Aircraft Statistics",
        "watchpoints_tr": "İstanbul Havalimanı (İGA), Sabiha Gökçen (SAW) ve Antalya havalimanları dış hat yolcu ve ticari uçak trafiği.",
        "watchpoints_en": "Istanbul Airport (IGA), Sabiha Gokcen (SAW), and Antalya international passenger and commercial flight movements.",
    },
)

# Annual recurring quarterly release templates: (month, day) in calendar year Y
QUARTERLY_FINANCIAL_TEMPLATES = (
    # Q4 / Full-Year (reported in Jan–Mar of year Y for FY Y-1)
    {
        "slug": "dal-q4", "month": 1, "day": 13, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Delta Air Lines", "match_terms": ("delta air lines", "delta"), "ticker": "DAL", "country": "ABD",
        "official_url": "https://ir.delta.com",
        "title_tr": "Delta Air Lines {period_tr} Finansal Sonuçları & Yeni Yıl Beklentisi",
        "title_en": "Delta Air Lines {period_en} Financial Results & Full-Year Guidance",
        "watchpoints_tr": "Kuzey Atlantik kurumsal ve premium kabin gelirleri (TRASM), sadakat programı (Amex) nakit akışı ve kapasite rehberliği.",
        "watchpoints_en": "Transatlantic & premium cabin TRASM trends, co-brand loyalty remuneration, and full-year EPS guidance.",
    },
    {
        "slug": "ual-q4", "month": 1, "day": 21, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "United Airlines", "match_terms": ("united airlines", "united"), "ticker": "UAL", "country": "ABD",
        "official_url": "https://ir.united.com",
        "title_tr": "United Airlines {period_tr} Finansal Sonuçları",
        "title_en": "United Airlines {period_en} Financial Results",
        "watchpoints_tr": "Uluslararası uzun menzil marjları, Pasifik ve Atlantik kapasite dağılımı ve Boeing dar gövde teslimat takvimi.",
        "watchpoints_en": "International long-haul margins, Pacific/Atlantic capacity allocation, and Boeing narrowbody fleet capex.",
    },
    {
        "slug": "ryanair-q3", "month": 1, "day": 27, "fy_offset": 0, "q_tr": "3Ç {fy} (Mali Yıl)", "q_en": "Q3 FY{fy}",
        "entity": "Ryanair Holdings", "match_terms": ("ryanair",), "ticker": "RYA.L", "country": "İrlanda",
        "official_url": "https://investor.ryanair.com",
        "title_tr": "Ryanair {period_tr} Finansal Sonuçları",
        "title_en": "Ryanair {period_en} Financial Results",
        "watchpoints_tr": "Kış sezonu ortalama bilet fiyatı (yield), yolcu başı yan gelir ve yaz sezonu 737 MAX kapasite planlaması.",
        "watchpoints_en": "Winter fare yield trajectory, ancillary revenue per guest, and summer 737 MAX fleet availability.",
    },
    {
        "slug": "boeing-q4", "month": 1, "day": 29, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Boeing", "match_terms": ("boeing",), "ticker": "BA", "country": "ABD",
        "official_url": "https://investors.boeing.com",
        "title_tr": "Boeing {period_tr} Finansal Sonuçları & Ticari Teslimat Raporu",
        "title_en": "Boeing {period_en} Financial Results & Commercial Deliveries",
        "watchpoints_tr": "737 MAX aylık üretim hızı, 787 ve 777X program takvimi, serbest nakit akışı (FCF) ve ticari uçak sipariş birikimi.",
        "watchpoints_en": "737 MAX monthly production rate, 787/777X delivery milestones, free cash flow, and commercial backlog.",
    },
    {
        "slug": "airbus-fy", "month": 2, "day": 19, "fy_offset": -1, "q_tr": "Yıl Sonu {fy} (FY)", "q_en": "Full-Year {fy}",
        "entity": "Airbus SE", "match_terms": ("airbus",), "ticker": "AIR.PA", "country": "Fransa / Avrupa",
        "official_url": "https://www.airbus.com/en/investors",
        "title_tr": "Airbus {period_tr} Finansal Sonuçları & Yeni Yıl Teslimat Hedefi",
        "title_en": "Airbus {period_en} Results & Annual Commercial Delivery Target",
        "watchpoints_tr": "Yıllık ticari uçak teslimat hedefi, A320neo/A321XLR üretim ramp-up hızı ve motor tedarik zinciri darboğazları.",
        "watchpoints_en": "Annual commercial aircraft delivery guidance, A321XLR ramp-up, and engine supply chain readiness.",
    },
    {
        "slug": "iag-fy", "month": 2, "day": 27, "fy_offset": -1, "q_tr": "Yıl Sonu {fy} (FY)", "q_en": "Full-Year {fy}",
        "entity": "International Airlines Group (IAG)", "match_terms": ("iag", "international airlines group", "british airways"), "ticker": "IAG.MC", "country": "İngiltere / İspanya",
        "official_url": "https://www.iairgroup.com/en/investors-and-shareholders",
        "title_tr": "IAG (British Airways & Iberia) {period_tr} Finansalları",
        "title_en": "IAG {period_en} Financial Results",
        "watchpoints_tr": "Kuzey Atlantik (BA) ve Güney Atlantik (Iberia) faaliyet marjları, serbest nakit üretimi ve temettü/geri alım politikası.",
        "watchpoints_en": "North & South Atlantic operating margins, free cash flow generation, and shareholder returns.",
    },
    {
        "slug": "thyao-fy", "month": 3, "day": 2, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Türk Hava Yolları", "match_terms": ("turkish airlines", "türk hava yolları", "thy"), "ticker": "THYAO", "country": "Türkiye",
        "official_url": "https://investor.turkishairlines.com",
        "title_tr": "Türk Hava Yolları (THY) {period_tr} Konsolide Bilanço (KAP)",
        "title_en": "Turkish Airlines (THY) {period_en} Consolidated Financial Results",
        "watchpoints_tr": "Yıllık EBITDAR marjı, Turkish Cargo gelir katkısı, yakıt dışı CASK disiplini, AJet performansı ve yeni yıl filo/kapasite hedefleri.",
        "watchpoints_en": "Full-year EBITDAR margin, Turkish Cargo contribution, ex-fuel CASK, AJet standalone results, and capacity guidance.",
    },
    {
        "slug": "pgsus-fy", "month": 3, "day": 4, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Pegasus Hava Yolları", "match_terms": ("pegasus",), "ticker": "PGSUS", "country": "Türkiye",
        "official_url": "https://www.pegasusyatirimciiliskileri.com",
        "title_tr": "Pegasus Hava Yolları {period_tr} Finansal Sonuçları (KAP)",
        "title_en": "Pegasus Airlines {period_en} Financial Results",
        "watchpoints_tr": "Sektör lideri EBITDAR marjı, misafir başı yan gelir (ancillary), CASK yönetimi ve Sabiha Gökçen dış hat büyüme rehberliği.",
        "watchpoints_en": "Industry-leading EBITDAR margin, ancillary revenue per guest, ex-fuel CASK, and SAW international growth guidance.",
    },
    {
        "slug": "afklm-fy", "month": 3, "day": 5, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Air France-KLM", "match_terms": ("air france-klm", "air france", "klm"), "ticker": "AF.PA", "country": "Fransa / Hollanda",
        "official_url": "https://www.airfranceklm.com/en/investors",
        "title_tr": "Air France-KLM {period_tr} Finansal Sonuçları",
        "title_en": "Air France-KLM {period_en} Financial Results",
        "watchpoints_tr": "Grup faaliyet marjı, KLM maliyet dönüşüm programı, Schiphol kapasite/ücret etkileri ve uzun menzil rezervasyon eğilimleri.",
        "watchpoints_en": "Group operating margin, KLM cost transformation, Schiphol tariff impacts, and long-haul forward bookings.",
    },
    {
        "slug": "lha-fy", "month": 3, "day": 6, "fy_offset": -1, "q_tr": "4Ç / Yıl Sonu {fy}", "q_en": "Q4 / FY {fy}",
        "entity": "Lufthansa Group", "match_terms": ("lufthansa",), "ticker": "LHA.DE", "country": "Almanya",
        "official_url": "https://investor-relations.lufthansagroup.com",
        "title_tr": "Lufthansa Group {period_tr} Finansal Sonuçları",
        "title_en": "Lufthansa Group {period_en} Annual Financial Results",
        "watchpoints_tr": "Ana marka (Lufthansa Airlines) turnaround planı, Lufthansa Technik & Cargo kârlılığı, ITA Airways entegrasyonu ve filo yenileme.",
        "watchpoints_en": "Core Lufthansa Airlines turnaround, Technik & Cargo earnings, ITA Airways synergy roadmap, and widebody deliveries.",
    },
    # Q1 (May), Q2/H1 (Jul-Aug), Q3/9M (Oct-Nov) cycles for year-round continuity
    {
        "slug": "lha-q1", "month": 4, "day": 30, "fy_offset": 0, "q_tr": "1Ç {fy}", "q_en": "Q1 {fy}",
        "entity": "Lufthansa Group", "match_terms": ("lufthansa",), "ticker": "LHA.DE", "country": "Almanya",
        "official_url": "https://investor-relations.lufthansagroup.com",
        "title_tr": "Lufthansa Group {period_tr} Finansal Sonuçları",
        "title_en": "Lufthansa Group {period_en} Financial Results",
        "watchpoints_tr": "İlk çeyrek mevsimsel marjlar, yaz rezervasyon dolulukları ve birim maliyet (CASK) seyri.",
        "watchpoints_en": "Q1 seasonal performance, summer forward bookings, and unit cost discipline.",
    },
    {
        "slug": "airbus-q1", "month": 5, "day": 2, "fy_offset": 0, "q_tr": "1Ç {fy}", "q_en": "Q1 {fy}",
        "entity": "Airbus SE", "match_terms": ("airbus",), "ticker": "AIR.PA", "country": "Fransa / Avrupa",
        "official_url": "https://www.airbus.com/en/investors",
        "title_tr": "Airbus {period_tr} Finansal Sonuçları & Teslimat Raporu",
        "title_en": "Airbus {period_en} Financial Results & Deliveries",
        "watchpoints_tr": "İlk çeyrek teslimat adedi, A320neo/A350 üretim temposu ve yıllık hedef teyidi.",
        "watchpoints_en": "Q1 commercial deliveries, A320neo/A350 production rates, and full-year guidance.",
    },
    {
        "slug": "thyao-q1", "month": 5, "day": 5, "fy_offset": 0, "q_tr": "1Ç {fy}", "q_en": "Q1 {fy}",
        "entity": "Türk Hava Yolları", "match_terms": ("turkish airlines", "türk hava yolları", "thy"), "ticker": "THYAO", "country": "Türkiye",
        "official_url": "https://investor.turkishairlines.com",
        "title_tr": "Türk Hava Yolları (THY) {period_tr} Bilanço (KAP)",
        "title_en": "Turkish Airlines (THY) {period_en} Financial Results",
        "watchpoints_tr": "Kış/bahar geçişi RASK/CASK dengesi, kargo gelirleri ve yaz sezonu kapasite planı.",
        "watchpoints_en": "Q1 RASK/CASK balance, cargo revenue contribution, and peak summer capacity outlook.",
    },
    {
        "slug": "pgsus-q1", "month": 5, "day": 8, "fy_offset": 0, "q_tr": "1Ç {fy}", "q_en": "Q1 {fy}",
        "entity": "Pegasus Hava Yolları", "match_terms": ("pegasus",), "ticker": "PGSUS", "country": "Türkiye",
        "official_url": "https://www.pegasusyatirimciiliskileri.com",
        "title_tr": "Pegasus Hava Yolları {period_tr} Finansal Sonuçları (KAP)",
        "title_en": "Pegasus Airlines {period_en} Financial Results",
        "watchpoints_tr": "Dış hat doluluk oranı, misafir başı yan gelir ve yaz sezonu yeni hat açılışları.",
        "watchpoints_en": "International load factor, ancillary revenue per guest, and summer network expansion.",
    },
    {
        "slug": "lha-q2", "month": 7, "day": 31, "fy_offset": 0, "q_tr": "2Ç / 6A {fy}", "q_en": "Q2 / H1 {fy}",
        "entity": "Lufthansa Group", "match_terms": ("lufthansa",), "ticker": "LHA.DE", "country": "Almanya",
        "official_url": "https://investor-relations.lufthansagroup.com",
        "title_tr": "Lufthansa Group {period_tr} Yarıyıl Finansal Sonuçları",
        "title_en": "Lufthansa Group {period_en} Half-Year Results",
        "watchpoints_tr": "Yaz zirvesi RASK eğilimleri, Kuzey Atlantik talebi ve yıllık EBIT rehberliği.",
        "watchpoints_en": "Peak summer RASK trends, transatlantic demand, and full-year EBIT guidance.",
    },
    {
        "slug": "thyao-q2", "month": 8, "day": 6, "fy_offset": 0, "q_tr": "2Ç / 6A {fy}", "q_en": "Q2 / H1 {fy}",
        "entity": "Türk Hava Yolları", "match_terms": ("turkish airlines", "türk hava yolları", "thy"), "ticker": "THYAO", "country": "Türkiye",
        "official_url": "https://investor.turkishairlines.com",
        "title_tr": "Türk Hava Yolları (THY) {period_tr} Yarıyıl Bilançosu (KAP)",
        "title_en": "Turkish Airlines (THY) {period_en} Half-Year Financial Results",
        "watchpoints_tr": "Yaz sezonu yolcu birim gelirleri, EBITDAR marjı ve transit yolcu büyümesi.",
        "watchpoints_en": "Summer passenger yields, EBITDAR margin, and international transit growth.",
    },
    {
        "slug": "pgsus-q2", "month": 8, "day": 10, "fy_offset": 0, "q_tr": "2Ç / 6A {fy}", "q_en": "Q2 / H1 {fy}",
        "entity": "Pegasus Hava Yolları", "match_terms": ("pegasus",), "ticker": "PGSUS", "country": "Türkiye",
        "official_url": "https://www.pegasusyatirimciiliskileri.com",
        "title_tr": "Pegasus Hava Yolları {period_tr} Yarıyıl Finansalları (KAP)",
        "title_en": "Pegasus Airlines {period_en} Half-Year Financial Results",
        "watchpoints_tr": "Yüksek sezon marjları, yan gelir büyümesi ve yakıt dışı birim maliyet kontrolü.",
        "watchpoints_en": "Peak season margins, ancillary growth, and ex-fuel CASK discipline.",
    },
    {
        "slug": "lha-q3", "month": 10, "day": 29, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "Lufthansa Group", "match_terms": ("lufthansa",), "ticker": "LHA.DE", "country": "Almanya",
        "official_url": "https://investor-relations.lufthansagroup.com",
        "title_tr": "Lufthansa Group {period_tr} Finansal Sonuçları",
        "title_en": "Lufthansa Group {period_en} Financial Results",
        "watchpoints_tr": "Birim gelirler (RASK), City Airlines maliyetleri, Lufthansa Technik kârlılığı ve Boeing teslimat etkisi.",
        "watchpoints_en": "Unit revenue (RASK), City Airlines expansion, Lufthansa Technik profitability, and Boeing delivery delays.",
    },
    {
        "slug": "airbus-q3", "month": 10, "day": 30, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "Airbus SE", "match_terms": ("airbus",), "ticker": "AIR.PA", "country": "Fransa / Avrupa",
        "official_url": "https://www.airbus.com/en/investors",
        "title_tr": "Airbus {period_tr} Finansal Sonuçları & Teslimat Güncellemesi",
        "title_en": "Airbus {period_en} Results & Commercial Delivery Guidance",
        "watchpoints_tr": "Yıllık ticari uçak teslimat hedefi, A321XLR teslimat hacmi ve motor tedarik darboğazı.",
        "watchpoints_en": "Commercial aircraft delivery target, A321XLR delivery ramp-up, and engine supplier constraints.",
    },
    {
        "slug": "thyao-q3", "month": 11, "day": 3, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "Türk Hava Yolları", "match_terms": ("turkish airlines", "türk hava yolları", "thy"), "ticker": "THYAO", "country": "Türkiye",
        "official_url": "https://investor.turkishairlines.com",
        "title_tr": "Türk Hava Yolları (THY) {period_tr} Bilanço & 9 Aylık Finansallar",
        "title_en": "Turkish Airlines (THY) {period_en} Financial Results",
        "watchpoints_tr": "EBITDAR marjı, Turkish Cargo gelir büyümesi, jet yakıtı crack spread etkisi ve AJet maliyet performansı.",
        "watchpoints_en": "EBITDAR margin, Turkish Cargo yield trends, jet fuel crack spread exposure, and AJet cost performance.",
    },
    {
        "slug": "ryanair-h1", "month": 11, "day": 4, "fy_offset": 0, "q_tr": "1Y / 2Ç {fy}", "q_en": "H1 {fy}",
        "entity": "Ryanair Holdings", "match_terms": ("ryanair",), "ticker": "RYA.L", "country": "İrlanda",
        "official_url": "https://investor.ryanair.com",
        "title_tr": "Ryanair {period_tr} Yarıyıl Finansal Sonuçları",
        "title_en": "Ryanair {period_en} Financial Results",
        "watchpoints_tr": "Yaz sezonu ortalama bilet fiyatı (yields), yolcu başı yan gelir ve Boeing 737 MAX teslimat takvimi.",
        "watchpoints_en": "Summer fare yield trends, ancillary revenue per passenger, and Boeing 737 MAX delivery schedule.",
    },
    {
        "slug": "pgsus-q3", "month": 11, "day": 5, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "Pegasus Hava Yolları", "match_terms": ("pegasus",), "ticker": "PGSUS", "country": "Türkiye",
        "official_url": "https://www.pegasusyatirimciiliskileri.com",
        "title_tr": "Pegasus Hava Yolları {period_tr} Bilanço & 9 Aylık Finansallar",
        "title_en": "Pegasus Airlines {period_en} Financial Results",
        "watchpoints_tr": "Dış hat doluluk oranı, CASK disiplini, yan gelir payı ve Sabiha Gökçen 2. pist kapasite çarpanı.",
        "watchpoints_en": "International load factor, ex-fuel CASK discipline, ancillary revenue per guest, and SAW runway 2 throughput.",
    },
    {
        "slug": "afklm-q3", "month": 11, "day": 6, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "Air France-KLM", "match_terms": ("air france-klm", "air france", "klm"), "ticker": "AF.PA", "country": "Fransa / Hollanda",
        "official_url": "https://www.airfranceklm.com/en/investors",
        "title_tr": "Air France-KLM {period_tr} Finansal Sonuçları",
        "title_en": "Air France-KLM {period_en} Financial Results",
        "watchpoints_tr": "KLM operasyonel marj iyileşmesi, Schiphol kapasite tavanı ve sonbahar Kuzey Atlantik talep eğilimleri.",
        "watchpoints_en": "KLM operating margin recovery, Schiphol flight cap headwinds, and autumn transatlantic bookings.",
    },
    {
        "slug": "iag-q3", "month": 11, "day": 7, "fy_offset": 0, "q_tr": "3Ç {fy} (9M)", "q_en": "Q3 {fy} (9M)",
        "entity": "International Airlines Group (IAG)", "match_terms": ("iag", "international airlines group", "british airways"), "ticker": "IAG.MC", "country": "İngiltere / İspanya",
        "official_url": "https://www.iairgroup.com/en/investors-and-shareholders",
        "title_tr": "IAG (British Airways & Iberia) {period_tr} Finansalları",
        "title_en": "IAG {period_en} Financial Results",
        "watchpoints_tr": "Kuzey Atlantik (BA) kârlılığı, Latin Amerika (Iberia) gücü ve hissedar temettü / geri alım programı.",
        "watchpoints_en": "Transatlantic premium cabin yields (BA), Latin America strength (Iberia), and shareholder distributions.",
    },
    {
        "slug": "iata-outlook-dec", "month": 12, "day": 10, "fy_offset": 1, "q_tr": "{fy} Sektör Finansal Görünümü", "q_en": "{fy} Global Industry Financial Outlook",
        "entity": "IATA (International Air Transport Association)", "match_terms": ("iata",), "ticker": "IATA", "country": "Küresel",
        "official_url": "https://www.iata.org/en/publications/economics/",
        "title_tr": "IATA Global Media Days & {period_tr} Raporu",
        "title_en": "IATA Global Media Days & {period_en} Forecast",
        "watchpoints_tr": "Küresel havayolu net kâr tahmini, yolcu başı net getiri, jet yakıtı fiyat varsayımı ve bölgesel kârlılık sıralaması.",
        "watchpoints_en": "Global airline net profit forecast, net margin per passenger, jet fuel price assumption, and regional profitability.",
    },
    {
        "slug": "lha-cmd-dec", "month": 12, "day": 15, "fy_offset": 1, "q_tr": "{fy} Kapasite & Filo Rehberliği", "q_en": "{fy} Winter/Summer Investor Update",
        "entity": "Lufthansa Group", "match_terms": ("lufthansa",), "ticker": "LHA.DE", "country": "Almanya",
        "official_url": "https://investor-relations.lufthansagroup.com",
        "title_tr": "Lufthansa Group Yatırımcı & {period_tr} Güncellemesi",
        "title_en": "Lufthansa Group {period_en} & Fleet Briefing",
        "watchpoints_tr": "Yeni yıl ASK kapasite büyüme planı, Allegris kabin dönüşüm hızı ve birim maliyet (CASK) hedefleri.",
        "watchpoints_en": "Next-year ASK capacity deployment, Allegris cabin retrofit pace, and unit cost targets.",
    },
    {
        "slug": "emirates-h1", "month": 11, "day": 11, "fy_offset": 0, "q_tr": "1Y {fy} Finansal Sonuçları", "q_en": "H1 FY{fy}",
        "entity": "Emirates Group", "match_terms": ("emirates",), "ticker": "EMIRATES", "country": "Birleşik Arap Emirlikleri",
        "official_url": "https://www.emirates.com/media-centre",
        "title_tr": "Emirates Group {period_tr} Sonuçları",
        "title_en": "Emirates Group {period_en} Half-Year Financial Results",
        "watchpoints_tr": "DXB transit talebi, kargo gelirleri ve geniş gövde kabin yenileme programı.",
        "watchpoints_en": "DXB hub transfer yields, SkyCargo tonnage, and A380/777 cabin retrofit capex.",
    },
    {
        "slug": "sia-h1", "month": 11, "day": 12, "fy_offset": 0, "q_tr": "1Y {fy} Finansal Sonuçları", "q_en": "H1 FY{fy}",
        "entity": "Singapore Airlines Group", "match_terms": ("singapore airlines",), "ticker": "C6L.SI", "country": "Singapur",
        "official_url": "https://www.singaporeair.com/en_UK/sg/about-us/information-for-investors/",
        "title_tr": "Singapore Airlines {period_tr} Sonuçları",
        "title_en": "Singapore Airlines Group {period_en} Financial Results",
        "watchpoints_tr": "Asya-Pasifik yolcu birim gelirleri, Scoot doluluk oranı ve yakıt maliyeti yönetimi.",
        "watchpoints_en": "Asia-Pacific passenger RASK moderation, Scoot LCC load factors, and Air India JV equity contribution.",
    },
    {
        "slug": "indigo-q3", "month": 1, "day": 24, "fy_offset": 0, "q_tr": "3Ç {fy}", "q_en": "Q3 FY{fy}",
        "entity": "IndiGo (InterGlobe Aviation)", "match_terms": ("indigo", "interglobe"), "ticker": "INDIGO.NS", "country": "Hindistan",
        "official_url": "https://www.goindigo.in/information/investor-relations.html",
        "title_tr": "IndiGo {period_tr} Finansal Sonuçları",
        "title_en": "IndiGo {period_en} Financial Results",
        "watchpoints_tr": " İç ve dış hat kapasite büyümesi, AOG telafisi ve A321XLR hazırlığı.",
        "watchpoints_en": "Domestic & international ASK growth, PW1100G AOG mitigation costs, and A321XLR long-haul rollout.",
    },
)


def _business_day(target):
    """Roll Saturday/Sunday disclosures forward to Monday."""
    if target.weekday() == 5:
        return target + timedelta(days=2)
    if target.weekday() == 6:
        return target + timedelta(days=1)
    return target


def _shift_months(year, month, delta):
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


def _generate_window_events(today):
    """Generate all recurring monthly traffic and quarterly financial disclosures within [today - 21d, today + 95d]."""
    window_start = today - timedelta(days=WINDOW_PAST_DAYS)
    window_end = today + timedelta(days=WINDOW_FUTURE_DAYS)
    generated = []

    # 1. Monthly recurring traffic reports across surrounding months
    for offset in range(-2, 5):
        rel_year, rel_month = _shift_months(today.year, today.month, offset)
        for tpl in MONTHLY_TRAFFIC_TEMPLATES:
            ev_date = _business_day(date(rel_year, rel_month, tpl["day"]))
            if not (window_start <= ev_date <= window_end):
                continue
            rep_year, rep_month = _shift_months(rel_year, rel_month, -tpl["report_lag_months"])
            rep_tr = f"{MONTHS_TR[rep_month]} {rep_year}"
            rep_en = f"{MONTHS_EN[rep_month]} {rep_year}"
            generated.append({
                "id": f"{tpl['slug']}-{rel_year}-{rel_month:02d}",
                "entity": tpl["entity"],
                "match_terms": tpl["match_terms"],
                "ticker": tpl["ticker"],
                "country": tpl["country"],
                "event_type": "traffic_report",
                "title_tr": tpl["title_tr"].format(rep_tr=rep_tr),
                "title_en": tpl["title_en"].format(rep_en=rep_en),
                "period": rep_tr,
                "period_en": rep_en,
                "date": ev_date.isoformat(),
                "official_url": tpl["official_url"],
                "watchpoints_tr": tpl["watchpoints_tr"],
                "watchpoints_en": tpl["watchpoints_en"],
            })

    # 2. Quarterly & annual financial disclosures across surrounding years
    for year in (today.year - 1, today.year, today.year + 1):
        for tpl in QUARTERLY_FINANCIAL_TEMPLATES:
            ev_date = _business_day(date(year, tpl["month"], tpl["day"]))
            if not (window_start <= ev_date <= window_end):
                continue
            fy = year + tpl["fy_offset"]
            period_tr = tpl["q_tr"].format(fy=fy)
            period_en = tpl["q_en"].format(fy=fy)
            generated.append({
                "id": f"{tpl['slug']}-{year}",
                "entity": tpl["entity"],
                "match_terms": tpl["match_terms"],
                "ticker": tpl["ticker"],
                "country": tpl["country"],
                "event_type": "financial_results",
                "title_tr": tpl["title_tr"].format(period_tr=period_tr),
                "title_en": tpl["title_en"].format(period_en=period_en),
                "period": period_tr,
                "period_en": period_en,
                "date": ev_date.isoformat(),
                "official_url": tpl["official_url"],
                "watchpoints_tr": tpl["watchpoints_tr"],
                "watchpoints_en": tpl["watchpoints_en"],
            })

    return generated


def _match_story_evidence(ev, stories):
    """Find a collected briefing story confirming a scheduled financial or traffic release."""
    if not stories:
        return None
    terms = ev.get("match_terms") or (ev["entity"].lower(),)
    is_fin = ev["event_type"] == "financial_results"
    fin_words = ("earnings", "revenue", "profit", "loss", "results", "guidance", "outlook", "bilanço", "finansal", "kâr", "gelir")
    trf_words = ("traffic", "passenger", "passengers", "load factor", "rpk", "yolcu", "trafik", "doluluk")
    keywords = fin_words if is_fin else trf_words

    for story in stories:
        if not isinstance(story, dict):
            continue
        orig = story.get("original_source") or {}
        haystack = f"{story.get('headline', '')} {orig.get('title', '')} {story.get('lead', '')}".lower()
        if not any(term in haystack for term in terms):
            continue
        if any(word in haystack for word in keywords):
            url = orig.get("url") or ""
            if url:
                return {"url": url, "headline": story.get("headline") or orig.get("title", "")}
    return None


def classify_event_status(target_date, today, has_verified_document=False):
    """Determine event status, days difference, and human badge."""
    delta_days = (target_date - today).days
    if delta_days < 0:
        if has_verified_document:
            return "REPORTED", delta_days, "Açıklandı (Doğrulandı)", "Reported (Verified)"
        return "REPORTED", delta_days, "Açıklandı (IR Sayfasında)", "Reported (Check IR)"
    elif delta_days == 0:
        return "TODAY", 0, "BUGÜN AÇIKLANIYOR", "TODAY"
    elif delta_days <= 3:
        return "THIS_WEEK", delta_days, f"🚨 {delta_days} Gün Kaldı", f"🚨 In {delta_days} Days"
    elif delta_days <= 7:
        return "THIS_WEEK", delta_days, f"Bu Hafta ({delta_days} gün)", f"This Week ({delta_days}d)"
    else:
        return "UPCOMING", delta_days, f"{delta_days} gün kaldı", f"In {delta_days} days"


def load_calendar(now=None, stories=None):
    """Return structured, sorted earnings & traffic release calendar relative to current date."""
    if now is None:
        today = datetime.now(timezone.utc).date()
    elif isinstance(now, datetime):
        today = now.date()
    elif isinstance(now, date):
        today = now
    else:
        today = datetime.now(timezone.utc).date()

    raw_events = _generate_window_events(today)
    items = []
    for ev in raw_events:
        ev_date = datetime.strptime(ev["date"], "%Y-%m-%d").date()
        matched = _match_story_evidence(ev, stories) if ev_date <= today else None
        doc_url = (matched or {}).get("url") or ev.get("document_url", "")
        has_doc = bool(doc_url)
        status_code, days_diff, badge_tr, badge_en = classify_event_status(ev_date, today, has_verified_document=has_doc)
        pub_status = "CONFIRMED_REPORTED" if (days_diff < 0 and has_doc) else ("PENDING_CONFIRMATION" if days_diff < 0 else "SCHEDULED")
        pub_status_tr = "Yayımlandı & Doğrulandı" if (days_diff < 0 and has_doc) else ("Yatırımcı İlişkileri Takvimi" if days_diff < 0 else "Planlandı")
        pub_status_en = "Published & Verified" if (days_diff < 0 and has_doc) else ("IR Schedule Window" if days_diff < 0 else "Scheduled")
        entity_en = ENTITY_EN_MAP.get(ev["entity"], ev["entity"])
        country_en = COUNTRY_EN_MAP.get(ev["country"], ev["country"])
        region = COUNTRY_REGION_MAP.get(country_en, "Europe")
        items.append({
            "id": ev["id"],
            "entity": ev["entity"],
            "entity_en": entity_en,
            "ticker": ev["ticker"],
            "country": ev["country"],
            "country_en": country_en,
            "region": region,
            "event_type": ev["event_type"],
            "event_type_label": "Financial Results" if ev["event_type"] == "financial_results" else "Monthly Traffic Report",
            "event_type_tr": "Financial Results" if ev["event_type"] == "financial_results" else "Monthly Traffic Report",
            "event_type_en": "Financial Results" if ev["event_type"] == "financial_results" else "Monthly Traffic Report",
            "title": ev["title_en"],
            "title_tr": ev["title_en"],
            "title_en": ev["title_en"],
            "period": ev.get("period_en", ev["period"]),
            "period_en": ev.get("period_en", ev["period"]),
            "date": ev["date"],
            "status": status_code,
            "days_diff": days_diff,
            "badge": badge_en,
            "badge_tr": badge_en,
            "badge_en": badge_en,
            "publication_status": pub_status,
            "publication_status_tr": pub_status_en,
            "publication_status_en": pub_status_en,
            "verification_date": today.isoformat(),
            "document_url": doc_url or ev.get("official_url", ""),
            "official_url": doc_url or ev.get("official_url", ""),
            "matched_headline": (matched or {}).get("headline", ""),
            "watchpoints": ev.get("watchpoints_en", ""),
            "watchpoints_tr": ev.get("watchpoints_en", ""),
            "watchpoints_en": ev.get("watchpoints_en", ""),
        })

    # Sort: future/today events first (ascending by days_diff), then recent past events (most recent first)
    upcoming = sorted([it for it in items if it["days_diff"] >= 0], key=lambda x: (x["days_diff"], x["id"]))
    past = sorted([it for it in items if it["days_diff"] < 0], key=lambda x: x["days_diff"], reverse=True)
    all_events = upcoming + past

    financial_count = sum(1 for it in all_events if it["event_type"] == "financial_results")
    traffic_count = sum(1 for it in all_events if it["event_type"] == "traffic_report")
    this_week_count = sum(1 for it in upcoming if it["days_diff"] <= 7)

    next_event = upcoming[0] if upcoming else None
    next_entity_en = (next_event.get("entity_en") or next_event["entity"]) if next_event else ""
    highlight_en = f"Next release: {next_entity_en} {next_event.get('period_en', next_event['period'])} ({next_event['badge_en']})" if next_event else "Active schedule"
    highlight_tr = f"En yakın açıklama: {next_event['entity']} ({next_event['badge_en']})" if next_event else highlight_en

    return {
        "status": "ok",
        "as_of": today.isoformat(),
        "total_events": len(all_events),
        "upcoming_count": len(upcoming),
        "this_week_count": this_week_count,
        "reported_count": len(past),
        "financial_count": financial_count,
        "traffic_count": traffic_count,
        "highlight_tr": highlight_tr,
        "highlight_en": highlight_en,
        "events": all_events,
    }
