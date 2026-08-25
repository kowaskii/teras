# TEFAS Günlük Fon Raporu

Belirtilen TEFAS fonlarının günlük getirisini, fon büyüklüğünü ve
büyüklükteki günlük değişimi raporlar. GitHub Actions ile her gün
otomatik çalışıp mail atar.

## Yerel kullanım

```bash
pip install -r requirements.txt
python3 main.py              # sadece terminale bas
python3 main.py --mail       # rapor + mail (ortam değişkenleri gerekli)
```

Takip edilen fonlar `main.py` içindeki `FONLAR` listesinde.

## Fon büyüklüğü değişimi nasıl hesaplanıyor?

**TEFAS API'si geçmiş fon büyüklüğü vermiyor** — `fonBilgiGetir` sadece
güncel değeri döndürür ve `tarih` / `basTarih` parametrelerini yok sayar.
Geçmiş veriyi veren eski `BindHistoryInfo` ucu ise kapatılmış (404).

Bu yüzden her çalışmada büyüklükler veri tarihine göre
`fon_gecmis.json`'a yazılır, sonraki çalışmada bu kayıtla karşılaştırılır.
Sonuçları:

- İlk çalışma baz kaydı oluşturur, değişim sütunu boş görünür.
- Karşılaştırma her zaman **en son kaydedilen** tarihe göre yapılır;
  raporun altındaki not hangi tarihle kıyaslandığını yazar.
- Aynı gün birden fazla çalıştırmak baz kaydı bozmaz.
- GitHub Actions'ta bu dosya her çalışmadan sonra repoya geri
  commit'lenir, böylece geçmiş kalıcı olur.

## GitHub Actions kurulumu

### 1. Repoyu GitHub'a gönder

```bash
gh repo create teras --private --source=. --push
# veya elle:
# git remote add origin git@github.com:KULLANICI/teras.git && git push -u origin main
```

Repo **private** olsun — mail adresin ve fon geçmişin herkese açık olmasın.

### 2. Gmail uygulama şifresi üret

1. Google hesabında **2 Adımlı Doğrulama**'yı aç (zorunlu, açık değilse
   uygulama şifresi seçeneği çıkmaz).
2. https://myaccount.google.com/apppasswords adresine git.
3. Bir isim ver (ör. "TEFAS Rapor") → 16 haneli şifreyi kopyala.

Bu şifre normal Gmail şifren **değildir** ve sadece mail göndermeye yarar;
istediğin an tek tıkla iptal edebilirsin.

### 3. Secret'ları tanımla

Repo → **Settings → Secrets and variables → Actions → New repository secret**

| Secret | Değer |
|---|---|
| `SMTP_KULLANICI` | Gönderen Gmail adresin |
| `SMTP_SIFRE` | 16 haneli uygulama şifresi (boşluksuz) |
| `MAIL_ALICI` | Alıcı adres. Birden fazlaysa virgülle ayır |

### 4. Test et

Repo → **Actions → TEFAS Günlük Fon Raporu → Run workflow**.

İlk çalışmada mail gelmeyebilir: o veri tarihi `fon_gecmis.json`'da zaten
kayıtlıysa script "zaten raporlanmış" deyip maili atlar. Zorlamak için
workflow'daki mail adımına geçici olarak `MAIL_HER_ZAMAN: "1"` ekle.

## Zamanlama

Her gün **06:44 UTC (09:44 TR)**. GitHub'ın zamanlayıcısı bu repoda tutarlı olarak ~30 dakika geciktiği için rapor fiilen 10:15 civarında düşer. Değiştirmek için
`.github/workflows/tefas-rapor.yml` içindeki `cron` satırını düzenle —
cron **UTC** çalışır, TR saati için 3 saat çıkar.

Hafta sonu ve tatillerde TEFAS yeni veri yayınlamaz. Script bunu fark eder
ve aynı raporu tekrar maillemez; workflow çalışır ama mail gitmez.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `SMTP_KULLANICI` | — | Gönderen adres (zorunlu) |
| `SMTP_SIFRE` | — | Uygulama şifresi (zorunlu) |
| `MAIL_ALICI` | — | Alıcı(lar), virgülle ayrılır (zorunlu) |
| `SMTP_SUNUCU` | `smtp.gmail.com` | Başka sağlayıcı için değiştir |
| `SMTP_PORT` | `465` | 465 = SSL, 587 = STARTTLS |
| `MAIL_HER_ZAMAN` | — | `1` ise yeni veri olmasa da mail atar |
| `EVDS_ANAHTAR` | — | TCMB EVDS anahtarı — üst bardaki TLREF ve AOFM için |

## Üst bar (piyasa göstergeleri)

| Gösterge | Kaynak | Anahtar |
|---|---|---|
| USD/TRY, EUR/TRY | TCMB günlük kur bülteni | gerekmez |
| ALTIN ons | api.gold-api.com (XAU/USD) | gerekmez |
| ALTIN gram | ons × USD/TRY ÷ 31,1035 (hesaplanır) | gerekmez |
| SOFR | New York FED resmi API | gerekmez |
| EURIBOR 3A | euribor-rates.eu (günlük), yedek ECB (aylık ort.) | gerekmez |
| TLREF | TCMB EVDS | **`EVDS_ANAHTAR` gerekir** |
| TCMB AOFM | TCMB EVDS | **`EVDS_ANAHTAR` gerekir** |

TLREF ve AOFM için ücretsiz anahtar: <https://evds2.tcmb.gov.tr> → üye ol →
Profil → API Anahtarı. Anahtarı repo secret'ı olarak `EVDS_ANAHTAR` adıyla
ekle ve workflow'daki mail adımının `env` bloğuna
`EVDS_ANAHTAR: ${{ secrets.EVDS_ANAHTAR }}` satırını koy. Anahtar yoksa bu iki
kutu "—" görünür, rapor yine basılır.

## Veri kaynağı

`https://www.tefas.gov.tr/api/funds/` — resmi ama **belgelenmemiş** JSON
uçları. TEFAS bunları haber vermeden değiştirebiliyor (bu projede bir kez
oldu: büyüklük alanı `fonGetiriBazliBilgiGetir`'den kaldırıldı). Rapor bir
gün boş gelirse uçların döndürdüğü alan adlarını kontrol et.

Yatırım tavsiyesi değildir.
