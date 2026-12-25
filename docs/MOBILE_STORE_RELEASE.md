# Özel Alan Adı (.com / .app), Bildirim Botu ve Mobil Mağaza (iOS & Android) Yayın Kılavuzu

Bu kılavuz `The Aviation Briefing` uygulamasını:
1. Türkiye'deki mobil operatör "Güvenli İnternet" ve kurumsal ağların `*.vercel.app` engelinden **kalıcı olarak kurtarmak**,
2. Sabah `08:00` otomatik **Telegram / E-posta Yönetici Bülteni** ve **Anlık FIR Kriz Uyarılarını** devreye almak,
3. **Apple App Store** ve **Google Play Store**'a Capacitor üzerinden paketleyip göndermek için gereken adımları içerir.

---

## 1. Özel Alan Adı Bağlama (`*.vercel.app` Engelini Kalıcı Aşma)

Türkiye'deki mobil operatör filtreleri ve kurumsal güvenlik duvarları paylaşımlı `*.vercel.app` alt alan adlarını sıklıkla engeller. Kendi özel alan adınızı (ör. `aviationbriefing.app` veya `theaviationbriefing.com`) bağladığınızda tüm mobil şebekelerde doğrudan açılır:

1. **Vercel Paneli:** `Project Settings → Domains` ekranından alan adınızı ekleyin.
2. **DNS Kayıtları (Domain Sağlayıcınızda):**
   - Kök domain (`@`): `A` kaydı -> `76.76.21.21`
   - Alt domain (`www`): `CNAME` kaydı -> `cname.vercel-dns.com`
3. **GitHub Secret Güncellemesi:** GitHub deponuzda `Settings → Secrets and variables → Actions` altına `PUBLIC_APP_URL = https://sizin-domaininiz.com` ekleyin (sabah bültenlerindeki linkler otomatik olarak yeni alan adınızı kullanır).
4. **Universal Links & App Links:**
   - iOS için `public/.well-known/apple-app-site-association` içindeki `TEAMID` alanını Apple Developer Team ID'niz ile değiştirin.
   - Android için `public/.well-known/assetlinks.json` içindeki `sha256_cert_fingerprints` değerini Play App Signing SHA-256 parmak izinizle güncelleyin.

---

## 2. Otomatik Sabah Yönetici Bülteni & Kritik FIR Uyarıları (Telegram + SMTP)

`briefing-pipeline.yml` her 3 saatlik tarama sonrasında `scripts/dispatch_alerts.py` betiğini çalıştırır:
- **Sabah 08:00 TSİ:** Günde yalnızca 1 kez *Today in 30 Seconds + Brent/Jet A-1 Crack + Öne Çıkan Doğrulanmış Haberler* özetini gönderir.
- **7/24 Kriz Radarı:** Yeni bir sivil uçuşa kapalı hava sahası (`DO_NOT_OPERATE` FIR) veya yeni bir `Critical + Breaking` gelişme tespit edildiğinde anında flaş uyarı geçer.

Aktifleştirmek için GitHub `Settings → Secrets and variables → Actions` bölümüne şu anahtarları eklemeniz yeterlidir:
- **Telegram Kanalı / Grubu için:**
  - `TELEGRAM_BOT_TOKEN`: `@BotFather` üzerinden alınan bot token'ı
  - `TELEGRAM_CHAT_ID`: Kanal veya grup ID'si (ör. `@aviationbriefing` veya `-100...`)
- **E-Posta Bülteni için (İsteğe Bağlı):**
  - `SMTP_HOST`, `SMTP_PORT` (`587`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `ALERT_EMAIL_RECIPIENTS`

Yerelde mesaj formatını test etmek için:
```powershell
Q:\DEV\.venv\Scripts\python.exe scripts\dispatch_alerts.py --dry-run --force-morning
```

---

## 3. iOS App Store & Google Play Store Paketleme (Capacitor)

Yayın öncesi tüm mağaza gereksinimlerini (ikon çözünürlükleri, `sw.js`, Apple Guideline 5.1.1(v) hesap silme beyanı, gizlilik ve kullanım koşulları) doğrulamak ve özel alan adınızla damgalanmış mobil web paketini üretmek için:

```powershell
Q:\DEV\.venv\Scripts\python.exe scripts\prepare_mobile_release.py --check --stage-dir .tmp\mobile-www --api-origin https://sizin-domaininiz.com
```

Node.js kurulu bir derleme makinesinde (macOS / Xcode veya Windows / Android Studio):
```bash
npm init -y
npm install @capacitor/core @capacitor/cli @capacitor/ios @capacitor/android @capacitor/splash-screen @capacitor/status-bar
npx cap add ios
npx cap add android
npx cap sync
```
- **iOS (Xcode):** `npx cap open ios` -> Bundle ID `com.aviationbriefing.executive`, Signing Team seçin -> `Product → Archive`.
- **Android (Android Studio):** `npx cap open android` -> `Build → Generate Signed App Bundle (.aab)`.
- **Mağaza İnceleme Notu (Apple Review Notes):** Uygulama ilk aşamada ücretsiz (Founder Early Access) yönetici istihbaratı sunar; isteğe bağlı e-posta senkronizasyonu kullanan kullanıcılar uygulama içinden `Menu → Desk & Pro Access → Delete Account & Erase All Data` adımıyla tüm hesap ve cihaz verilerini anında kalıcı olarak silebilir (Guideline 5.1.1(v) tam uyumlu).
