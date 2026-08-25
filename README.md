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

Takip edilen fonlar `main.py` içindeki `FON_GRUPLARI` listesinde. Her grup
raporda belirgin bir çizgiyle ayrılır; grup içi sıra listedeki sıradır.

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

Her gün **06:45 UTC (09:45 TR)**. GitHub'ın zamanlayıcısı bu repoda tutarlı
olarak ~30 dakika geciktiği için rapor fiilen 10:15 civarında düşer. Değiştirmek için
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

## Üst bar (piyasa göstergeleri)

### Hangi güne ait?

Fon satırları raporun **veri tarihine (T)** aittir. Üst bardaki piyasa
göstergelerinin hepsi ise **T-1 gününün kapanış/fixing değeridir**;
kutulardaki değişim de T-1'in kendi günlük değişimidir (T-1'e karşı T-2).

Sebebi: TEFAS fiyatı kapanmış bir fiyat, canlı spot kur/altın ise gün içi.
İkisini aynı kutuda göstermek yanıltıcı oluyordu. `piyasa.topla()` fon veri
tarihini alıp her kaynaktan **T-1'e kadarki son gözlemi** seçer — hafta sonu
ve tatiller böylece kendiliğinden doğru güne oturur.

Her kutuda göstergenin değeri ve günlük değişimi yazar. Oran
göstergeleri (TLREFK, AOFM, SOFR, EURIBOR) virgülden sonra **iki hane**
gösterir ve değişimleri *puan* cinsindendir; kur/altın kutularında değişim
hem mutlak hem yüzde yazar. Tarih kutularda yazmaz; raporun başlığındaki
veri tarihi yeterlidir.

| Gösterge | Kaynak |
|---|---|
| TLREFK | Borsa İstanbul `/datum/TLREFKORANI_D.zip` (yedek: `tlrefkorani.csv`) |
| TCMB AOFM | TCMB EVDS 3 (`TP.APIFON4`) |
| USD/TRY, EUR/TRY | TCMB kur bülteni arşivi (`kurlar/YYYYAA/GGAAYYYY.xml`) |
| ALTIN ons | LBMA altın öğleden sonra fixing'i (`prices.lbma.org.uk`) |
| ALTIN gram | ons × USD/TRY ÷ 31,1035 (aynı günün ikisinden) |
| SOFR | New York FED resmi API |
| EURIBOR | euribor-rates.eu **1 aylık**, yedek ECB (aylık ort.) |

EURIBOR kutusunda vade yazmaz; gösterilen değer **1 aylık** EURIBOR'dur.

Hiçbiri API anahtarı istemiyor. Önceki (T-2) değerler de kaynağın
kendisinden geldiği için değişim ilk çalıştırmada bile doğru çıkar;
`piyasa_gecmis.json` yalnızca bir kaynak geçmiş vermezse yedek olarak
devreye girer. Bu dosya her çalışmadan sonra repoya commit'lenir; gösterge
başına son 30 kayıt tutulur.

### Altın kaynağı neden değişti?

`api.gold-api.com` canlı spot veriyor, geçmiş vermiyor — T-1 kapanışı
gerektiği için LBMA'nın günlük fixing serisine geçildi. LBMA hafta sonu ve
Londra tatillerinde yayın yapmaz; o günler atlanır, bir önceki fixing
kullanılır.

### EVDS notu

TCMB, EVDS 2'yi **EVDS 3**'e taşıdı. Anahtarla çalışan eski uç
(`evds2.tcmb.gov.tr/service/evds/...`) artık 302 ile EVDS 3 anasayfasına
yönlendiriyor, yani çalışmıyor — bu yüzden `EVDS_ANAHTAR` kaldırıldı. Veri
şimdi EVDS 3 arayüzünün kullandığı anahtarsız uçtan çekiliyor:
`POST https://evds3.tcmb.gov.tr/igmevdsms-dis/fe`.

### TLREFK notu

TLREFK (TL Gecelik Katılım Referans Getiri Oranı) **EVDS'te yayınlanmıyor** —
EVDS 3 arama servisi bu isimle hiçbir seri döndürmüyor; EVDS'teki tek seri
katılım tarafı olmayan TLREF (`TP.BISTTLREF.ORAN`).

Ama Borsa İstanbul veri dosyalarını `/datum/` dizininde **ücretsiz ve
anahtarsız** yayınlıyor. Dizin yapısı
<https://www.borsaistanbul.com/files/DataFilePaths.zip> içindeki tabloda:

| Dosya | İçerik |
|---|---|
| `TLREFKORANI_D.zip` | Tüm geçmiş (UTF-16, `;` ayraçlı, tarih GG/AA/YYYY) |
| `tlrefkorani.csv` | Yalnızca son gün |

`piyasa.tlrefk()` önce arşiv zip'ini çeker — T-1 ve T-2 birlikte geldiği
için günlük değişim ilk çalıştırmada doğru çıkar. Zip alınamazsa günlük
CSV'ye düşer; o durumda değişim `piyasa_gecmis.json`'dan hesaplanır. İkisi de
başarısız olursa kutu EVDS'teki TLREF'e düşer ve **başlığı da TLREF olur** —
yani kutuda TLREFK yazıyorsa değer gerçekten TLREFK'tir.

## Veri kaynağı

`https://www.tefas.gov.tr/api/funds/` — resmi ama **belgelenmemiş** JSON
uçları. TEFAS bunları haber vermeden değiştirebiliyor (bu projede bir kez
oldu: büyüklük alanı `fonGetiriBazliBilgiGetir`'den kaldırıldı). Rapor bir
gün boş gelirse uçların döndürdüğü alan adlarını kontrol et.

Yatırım tavsiyesi değildir.
