# NBA Monte Carlo Pro (Android)

Masaüstü Tkinter uygulamasının Android (Kivy) portu. Model, simülasyon, NBA API,
tracker, arşiv ve analiz mantığı `core.py` içinde orijinal koddan aynen alınmıştır;
`main.py` yalnızca mobil arayüzdür.

## APK nasıl alınır (GitHub Actions)
1. GitHub'da yeni bir repo aç (private olabilir).
2. Bu klasörün **tüm içeriğini** (gizli `.github` klasörü dahil) repoya yükle / push et.
3. Repo > **Actions** sekmesi > "Build Android APK" çalışır (ilk derleme ~25-40 dk).
   Elle başlatmak için: Actions > Build Android APK > **Run workflow**.
4. Bitince çalıştırmanın sayfasında **Artifacts > nba-monte-carlo-apk** dosyasını indir,
   zip'ten çıkan `.apk`'yı telefona at ve kur (Bilinmeyen kaynaklara izin ver).

## Notlar
- Veriler (bahisler, log, arşiv, cache) uygulamanın kendi klasöründe saklanır.
- Mobil ekranda tablolar yerine kartlar vardır: tarama/log/arşiv satırına dokunarak işlem yaparsın.
- NBA API (stats.nba.com) bazen yavaş/zaman aşımı verir; uygulama yedek olarak cache'i kullanır.
