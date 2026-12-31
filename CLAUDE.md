@AGENTS.md

# Aviation Briefing üzerinde çalışma

Bu depoda Türkçe iletişim kur. Yeni oturumda önce `git status -sb` ve `git log -3 --oneline` ile çalışılan dalı ve yerel değişiklikleri kontrol et. GitHub deposu `hasanozver2-lab/aviation-briefing-app`. Vercel, `main` dalını `aviation-briefing-app-drvd` projesine yayımlar. `briefing-data` dalı otomatik üretilen haber arşivini tutar.

## Kodun yerleşimi

- `public/index.html` haber akışını, okuma ekranını ve olay gönderimini içerir. Mobil stiller `public/aviation/reader.css`, çevrimdışı davranış `public/sw.js` içindedir.
- `public/admin.html` yönetici istatistiklerini, `public/marketing/center.js` kampanyaları ve takvimi yönetir.
- `api/briefing.py` Vercel'deki `/api/briefing` isteklerini karşılar. Ortak hesap ve yetki kodu `api/_commercial.py`, sayaçlar `api/_telemetry.py` içindedir. Yönlendirme değişirse `api/index.py` ve `scripts/dev_server.py` dosyalarını da kontrol et.
- `scripts/build_pages.py` statik kopyayı üretir. Üretilmiş dosyaları elle değiştirme.

## Yerel geliştirme

Python 3.11 veya üzerini kullan. Windows PowerShell'de depo kökünden çalıştır.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pytest playwright
.\.venv\Scripts\python.exe -m pytest -q tests/test_owner_analytics.py tests/test_marketing_center.py tests/test_reader_theme.py
```

Tarayıcı testleri sistemde Chromium veya Chrome arar. Atlanan testler için `-rs` ile gerekçeyi kontrol et. Yerel sunucuyu güvenilir ağda `.\.venv\Scripts\python.exe scripts/dev_server.py` komutuyla başlat. Adres `http://localhost:8090`. Sunucu yerel ağa da açılır.

## Analitik ve veri güvenliği

- Testlerde sahte veri ve ayrı Redis kullan. Üst klasördeki `.env` de okunabilir. Üretim anahtarlarını yerel ortama kopyalama, çıktılara veya repoya ekleme. Vercel Preview ve Production aynı Redis'e bağlı olabilir.
- `story_open` bir haber açıldığında ve farklı bir habere geçildiğinde bir kez artar. Yeniden çizim ve geçersiz geçişler sayılmamalı. Tekil okuyucu sayısı tahminidir. Günlük sayımlar UTC kullanır.
- `/admin` günlük ve kaynak bazındaki görüntülemeleri genel toplamla karşılaştırır. Redis yazma denemesi sadece rastgele bir `aerobrief:probe:*` anahtarı kullanır. Anahtar 30 saniyede silinir. Toplamlar, günlük görüntülemeler ve okuyucular için beklenen TTL değeri `-1`. Kampanya ekranı son 14 günü gösterir.
- Upstash HTTP 200 döndürse de her komutun sonucunu kontrol et. Kısmen uygulanmış bir komut grubunu tekrar göndermek sayıları şişirebilir. Geçici yerel kayıtlar kendiliğinden Redis'e taşınmaz.
