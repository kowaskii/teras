# TEFAS Günlük Fon Raporu

Belirtilen TEFAS fonlarının günlük getirisini, fon büyüklüğünü ve
büyüklükteki günlük değişimi; üstünde piyasa göstergelerini ve pay
endekslerini raporlar. Her gün cron-job.org'un tetiklediği GitHub Actions
işiyle otomatik çalışıp mail atar.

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
| `MAIL_ALICI` | **To** alıcıları. Birden fazlaysa virgülle ayır |
| `MAIL_CC` | *(isteğe bağlı)* **Cc** alıcıları, yine virgülle ayrılır |

### 4. Test et

Repo → **Actions → TEFAS Günlük Fon Raporu → Run workflow**.

İlk çalışmada mail gelmeyebilir: o veri tarihi `fon_gecmis.json`'da zaten
kayıtlıysa script "zaten raporlanmış" deyip maili atlar. Zorlamak için
workflow'daki mail adımına geçici olarak `MAIL_HER_ZAMAN: "1"` ekle.

### To / Cc ayrımı

Asıl alıcılar `MAIL_ALICI`'ya, bilgi alıcıları `MAIL_CC`'ye yazılır; ikisi
de virgülle ayrılmış liste kabul eder:

```bash
export MAIL_ALICI="ali@sirket.com, veli@sirket.com"
export MAIL_CC="mudur@sirket.com, ekip@sirket.com"
```

`MAIL_CC` boş bırakılırsa mailde Cc başlığı hiç oluşmaz. Aynı adres her
iki listede de varsa Cc'den elenir — yoksa mail o kişiye iki kez giderdi.
Gönderilecek adresleri `smtplib.send_message()` To/Cc başlıklarından
kendisi çıkarır.

GitHub Actions için `MAIL_CC`'yi de secret olarak tanımlaman gerekir
(Settings → Secrets and variables → Actions); tanımlanmazsa boş gelir ve
mail yalnız To alıcılarına gider.

## Zamanlama (cron-job.org)

GitHub'ın kendi `schedule` cron'u kaldırıldı: bu repoda tetikleme 30-50 dakika
gecikiyordu, yani 09:35'e kurulan iş 10:05-10:25 arasında düşüyordu. Gecikme
GitHub tarafında kuyruk kaynaklı ve kullanıcı ayarıyla düzelmiyor.

Yerine **cron-job.org** kullanılıyor: saati geldiğinde GitHub'ın
`workflow_dispatch` API'sine bir POST atıyor, workflow saniyeler içinde
başlıyor. Workflow dosyasında artık yalnız `workflow_dispatch` var, o yüzden
GitHub kendi başına hiç tetiklemiyor.

### 1. GitHub token'ı üret

[Settings → Developer settings → Personal access tokens → Fine-grained tokens](https://github.com/settings/personal-access-tokens/new)

| Alan | Değer |
|---|---|
| Token name | `cron-job-teras` |
| Expiration | En fazla 1 yıl (bitince yenilemen gerekir) |
| Repository access | Only select repositories → `kowaskii/teras` |
| Permissions → Actions | **Read and write** |

Başka izin gerekmiyor. `Generate token` deyip çıkan `github_pat_...` değerini
kopyala — bir daha gösterilmez.

### 2. cron-job.org'da işi kur

[cron-job.org](https://cron-job.org) üzerinde üye ol, **Create cronjob**:

| Alan | Değer |
|---|---|
| Title | `TEFAS günlük rapor` |
| URL | `https://api.github.com/repos/kowaskii/teras/actions/workflows/tefas-rapor.yml/dispatches` |
| Execution schedule | *Every day* → saat `09`, dakika `35` |
| Timezone | `Europe/Istanbul` (TR saatini doğrudan gir, UTC çevirisi yok) |

Sonra **Advanced** sekmesi:

| Alan | Değer |
|---|---|
| Request method | `POST` |
| Request body | `{"ref":"main"}` |

Ve **Headers** kısmına üç satır:

```
Accept: application/vnd.github+json
Authorization: Bearer github_pat_BURAYA_TOKEN
X-GitHub-Api-Version: 2022-11-28
```

`Save` de. GitHub bu isteğe **204 No Content** döner; cron-job.org bunu başarılı
sayar. İş listesinde son çalıştırma durumu yeşil değilse `History` sekmesinden
dönen gövdeye bak — hata mesajı orada yazar.

### 3. Doğrula

`Run now` (veya `TEST RUN`) düğmesine bas, GitHub'da **Actions** sekmesinde
işin başladığını gör. Terminalden aynı isteği atmak istersen:

```bash
curl -i -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer github_pat_..." \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  https://api.github.com/repos/kowaskii/teras/actions/workflows/tefas-rapor.yml/dispatches \
  -d '{"ref":"main"}'
```

`HTTP/2 204` beklenen cevap. `404` gelirse token'ın Actions izni yok ya da repo
seçilmemiş; `422` gelirse `ref` yanlış ya da workflow dosyası henüz `main`'e
push edilmemiş.

### Notlar

- `workflow_dispatch` API'si **yalnız varsayılan dalda** duran workflow dosyası
  için çalışır. `.github/workflows/tefas-rapor.yml` `main`'de olmalı.
- Mail'i zorlamak istersen gövdeye input ekle:
  `{"ref":"main","inputs":{"mail_zorla":"true"}}` — API'de input değerleri
  string gönderilir.
- Token süresi dolduğunda istek `401` döner ve rapor sessizce gelmez;
  cron-job.org'un başarısızlık maili bildirimini (`Notifications` → *on failure*)
  açık tutmak iyi olur.
- Hafta sonu ve tatillerde TEFAS yeni veri yayınlamaz. Script bunu fark eder
  ve aynı raporu tekrar maillemez; workflow çalışır ama mail gitmez.

## Ortam değişkenleri

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `SMTP_KULLANICI` | — | Gönderen adres (zorunlu) |
| `SMTP_SIFRE` | — | Uygulama şifresi (zorunlu) |
| `MAIL_ALICI` | — | **To** alıcı(ları), virgülle ayrılır (zorunlu) |
| `MAIL_CC` | — | **Cc** alıcı(ları), virgülle ayrılır (isteğe bağlı) |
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
| TÜFE (yıllık) | TCMB EVDS 3 `TP.TUKFIY2025.GENEL` (TÜİK, aylık) |

EURIBOR kutusunda vade yazmaz; gösterilen değer **1 aylık** EURIBOR'dur.

### TLREFK kutusundaki reel rakam

TLREFK'nin hemen yanında, küçük puntoyla, enflasyondan arındırılmış hali
yazar (ör. `36,80% · reel +5,05 puan`); kutunun altında da hangi TÜFE'ye
göre hesaplandığı görünür (`TÜFE %31,75 · Tem 2026`).

- Hesap **basit farktır**: `TLREFK − yıllık TÜFE`. Bileşik (Fisher) reel
  getiri değil; istenirse `piyasa.topla()` içindeki tek satır değişir.
- Yıllık TÜFE, `TP.TUKFIY2025.GENEL` serisinin son gözlemi ile 12 ay
  öncesi karşılaştırılarak bulunur. TÜİK endeksi **2025=100**'e bazladı;
  eski `TP.FG.J0` serisi arşive alınıp 01-2026'da kesildiği için o
  kullanılamıyor.
- TÜFE aylık yayınlandığından bu rakam ayın enflasyon açıklamasına kadar
  sabit kalır — günlük oranın aksine her gün değişmez, bu yüzden ait
  olduğu ay kutuda yazar.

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

## Endeks şeridi

Üst barın hemen altında, fon tablosunun üstünde, **daha küçük puntoyla**
yedi pay endeksi yazar: iki BIST, iki geniş ABD endeksi ve fon
temalarıyla eşleşen üç tematik endeks (enerji, teknoloji,
elektrifikasyon). Bunlar da üst bar gibi **T-1 kapanışıdır**; kutuda
endeksin seviyesi ve günlük **yüzde** değişimi görünür (endeks seviyesinde
puan farkı okunaklı bir bilgi taşımadığı için yüzde tercih edildi).

| Endeks | Kaynak |
|---|---|
| BIST 100 (`XU100`) | TCMB EVDS 3 `TP.MK.F.BILESIK` (arşiv) + BIST `/datum/PayEndeksleri.zip` (son gün) |
| BIST Katılım 100 (`XK100`) | BIST `/datum/PayEndeksleri.zip` + TradingView tarayıcısı (yalnız önceki kapanış) |
| S&P 500 | FT grafik ucu (`markets.ft.com/data/chartapi/series`) |
| S&P 500 Shariah | FT grafik ucu |
| S&P 500 Energy (`SP500-10`, sektör) | FT grafik ucu |
| Nasdaq-100 Tech (`NDXT`) | FT grafik ucu |
| EN Electrification (`ELECP`, Euronext) | FT grafik ucu |

### BIST tarafında T-1 nasıl garanti ediliyor?

`PayEndeksleri.zip` **yalnızca son işlem gününü** veriyor; BIST endeks
seviyelerini geçmişe dönük veren başka bir Borsa İstanbul kaynağı da yok
(günlük bülten arşivi `thb…zip` hisse bazlı, endeks değeri içermiyor;
`EVM_ENDEKSVOLATILITE.D.zip` yalnız volatilite taşıyor; `DataStore`
girişli/ücretli; `_D.zip` kalıbında bir endeks arşivi mevcut değil).

**BIST 100** için boşluğu TCMB EVDS dolduruyor: `TP.MK.F.BILESIK` =
*"(PRICE INDICES) BIST-100 (XU100), According to Closing Price"*, tam
günlük geçmişiyle. İki kaynak `tlrefk()`'teki kalıbın aynısıyla
birleşiyor — EVDS arşivi verir, günlük dosya en taze kapanışı — ve tarihe
göre tekilleştirilip T-1 seçilir. İkisi aynı günde birebir aynı değeri
veriyor (25.08.2026 → `14473.42`), yani aynı seri.

**BIST Katılım 100** için hiçbir yerde tarihsel seri yayınlanmıyor (EVDS'te
yok, FT'de yok). Seviyesi BIST'in günlük dosyasından geliyor; günlük
değişim için gereken T-2 ise TradingView'ın tarayıcı ucundan
(`scanner.tradingview.com`) tamamlanıyor: dönen kayıtta son barın
kapanışı, günlük farkı ve bar zamanı var, `kapanış − fark` bir önceki
kapanışı veriyor.

Buradaki tek risk seans saatinde bu alanın **gün içi** fiyata dönmesi.
`bist_endeksleri()` bunu üç koşulla kesiyor — TradingView'dan **hiçbir
zaman seviye alınmıyor, yalnız önceki kapanış alınıyor**; o da ancak
(1) barın günü bizim seçtiğimiz günle aynıysa ve (2) barın kapanışı bizim
BIST dosyasından aldığımız değerle birebir tutuyorsa. Seans açıkken bar
bugünündür, koşul tutmaz ve kutu `piyasa_gecmis.json`'daki kayda düşer.
Çapraz doğrulandı: TradingView'ın XU100 önceki kapanışı EVDS'in T-2
değeriyle aynı (`14501.49`), değişim de aynı (`-0,19%`).

Not: TradingView'ın BIST verisi lisanslı ve 15 dk gecikmeli bir akış;
TCMB/BIST dosyalarının aksine resmî bir açık veri kaynağı değil. Yalnız
"önceki kapanış" için ve elenebilir bir yardımcı olarak kullanılıyor —
kaldırılırsa Katılım 100'ün değişimi yerel geçmişten gelmeye devam eder,
seviyesi hiç etkilenmez.

Seçim sırası (`piyasa._sec_endeks` + `main.endeks_t1_kilitle`):

1. Kaynağın **T-1'e kadarki en yeni** gözlemi — T-1'i geçen bir gün asla seçilmez.
2. Yerel geçmişte daha taze ama yine T-1'i geçmeyen bir kayıt varsa o.
3. Hiçbiri yoksa en yeni kapanış — kutuyu boş bırakmaktansa. Bu durum
   pratikte yalnız geçmiş bir tarih için rapor üretilirse görülür; günlük
   akışta 1. adım her zaman tutar.

### Rapor saatinde hangi gün gelir?

`PayEndeksleri.zip` günde bir kez, **BIST kapanışından hemen sonra**
(~18:20 TR) güncelleniyor — `Last-Modified` başlığı bunu doğruluyor. İş
09:35'te çalıştığında dosyada hâlâ **bir önceki seansın**
kapanışı var, yani gün içi bir değer hiçbir zaman rapora girmiyor. Rapor
akşam kapanıştan sonra elle çalıştırılırsa dosyada T'nin kapanışı olur;
yukarıdaki 1. adım onu eler, 2. adım kutuyu T-1'e çeker.

Zip'in içinde fiyat ve getiri endeksi olmak üzere iki CSV var; kullanılan
`FiyatEndeksleri_PriceIndices.csv`, dosya tek baytlık (cp1254).

### Yurt dışı endekslerde neden FT?

Üçünün de resmi kaynağı kapalı:

- **S&P DJI** (`spglobal.com/spdji`) istekleri 403 ile kesiyor.
- **Euronext** (`live.euronext.com`) AJAX yanıtlarını AES ile şifreliyor;
  çözmek için sayfadan anahtar kazımak ve bir şifreleme bağımlılığı eklemek
  gerekiyordu.
- **FRED**'in `fredgraph.csv`'si bot korumasına takılıyor.

FT'nin grafik ucu üçünü de anahtarsız, günlük kapanış olarak veriyor.
Değerler doğrulandı: ELECP Euronext'in kendi serisiyle, S&P 500 de FRED'in
`SP500` serisiyle **birebir** aynı çıkıyor. Uç sembol değil FT'nin iç
kimliğini (`xid`) istiyor; yeni bir endeks eklemek için
`markets.ft.com/data/searchapi/searchsecurities?query=...` ile kimliği bulup
`piyasa.FT_XID`'e yaz, `piyasa.endeksler()` içindeki listeye ekle.
Şeritte satır başına kaç kutu olacağı `main.ENDEKS_SUTUN` ile ayarlanır;
son satır eksik kalırsa boş hücreyle tamamlanır, sütun genişlikleri
kaymaz. Terminalde şerit 4'erli basılır (tablo 112 karakter, 7 kutu tek
satıra sığmıyor).

## Veri kaynağı

`https://www.tefas.gov.tr/api/funds/` — resmi ama **belgelenmemiş** JSON
uçları. TEFAS bunları haber vermeden değiştirebiliyor (bu projede bir kez
oldu: büyüklük alanı `fonGetiriBazliBilgiGetir`'den kaldırıldı). Rapor bir
gün boş gelirse uçların döndürdüğü alan adlarını kontrol et.

Yatırım tavsiyesi değildir.
