#!/usr/bin/env python3
"""
Üst bar için piyasa göstergeleri.

Göstergelerin HEPSİ T-1 gününün kapanış/fixing değeridir: fon verisinin
tarihi T ise, üst barda T'den önceki son iş gününe ait değer yazar. Böylece
canlı (gün içi) fiyatla kapanmış fon fiyatı aynı kutuda karışmaz.

Her fonksiyon başarısız olursa None döner; rapor yine de basılır.
Kaynaklar (hepsinin erişimi anahtarsız):
    TLREFK           -> Borsa İstanbul /datum/ veri dosyaları
    USDTRY / EURTRY  -> TCMB kur bülteni arşivi (kurlar/YYYYAA/GGAAYYYY.xml)
    ALTIN ons        -> LBMA altın öğleden sonra fixing'i (gold_pm.json);
                        LBMA erişilemezse FT'deki COMEX ön ay vadeli kapanışı
    ALTIN gram TL    -> ons * USDTRY / 31.1034768  (aynı günün ikisinden)
    SOFR             -> New York FED resmi API
    EURIBOR 1A       -> euribor-rates.eu (günlük); yedek: ECB (aylık ort.)
    TÜFE (yıllık)    -> TCMB EVDS 3 (TP.TUKFIY2025.GENEL); TLREFK kutusunda
                        oranın yanına "reel" rakamı olarak girer
    TLREF, AOFM      -> TCMB EVDS 3 (evds3.tcmb.gov.tr/igmevdsms-dis/fe)
    XU100            -> TCMB EVDS 3 (TP.MK.F.BILESIK, arşiv)
                        + Borsa İstanbul /datum/PayEndeksleri.zip (son gün)
    XK100            -> Borsa İstanbul /datum/PayEndeksleri.zip
                        + TradingView tarayıcısı (yalnız önceki kapanış)
    S&P 500, S&P 500 Shariah, S&P 500 Energy, NDXT, ELECP
                     -> FT grafik ucu (markets.ft.com)

NOT (EVDS): TCMB, EVDS 2'yi EVDS 3'e taşıdı. Anahtarla çalışan eski uç
(evds2.tcmb.gov.tr/service/evds/...) artık 302 ile EVDS 3 anasayfasına
yönlendiriyor, yani çalışmıyor. EVDS 3'ün web arayüzünün kullandığı uç
anahtar istemiyor; bu yüzden EVDS_ANAHTAR gerekmiyor.

NOT (ALTIN): api.gold-api.com canlı spot veriyor, geçmiş vermiyor; T-1
kapanışı gerektiği için LBMA'nın günlük fixing serisine geçildi. LBMA
hafta sonu ve Londra tatillerinde yayın yapmaz, o günler atlanır.

NOT (TLREFK): TLREFK EVDS'te yayınlanmıyor (EVDS 3 arama servisi bu isimle
hiçbir seri döndürmüyor). Ama Borsa İstanbul veri dosyalarını /datum/
dizininde ücretsiz yayınlıyor: TLREFKORANI_D.zip tüm geçmişi, tlrefkorani.csv
son günü verir. Dizin yapısı borsaistanbul.com/files/DataFilePaths.zip
içindeki tabloda. TLREFK çekilemezse kutu EVDS'teki TLREF serisine
(TP.BISTTLREF.ORAN) düşer ve başlığı da TLREF olur.

NOT (BIST ENDEKSLERİ): BIST endeks seviyelerini geçmişe dönük veren bir
Borsa İstanbul dosyası yok — /datum/ dizinindeki PayEndeksleri.zip yalnız
son işlem gününü taşıyor, günlük bülten arşivi (thb...zip) hisse bazlı,
DataStore ise girişli/ücretli. BIST 100 için TCMB EVDS'teki TP.MK.F.BILESIK
serisi bu boşluğu dolduruyor ("BIST-100 (XU100), According to Closing
Price"); değeri BIST'in kendi dosyasıyla birebir aynı çıkıyor. EVDS o günün
kapanışını sabah ~09:00'da yüklediği için tek başına bırakılmadı, günlük
dosyayla birleştiriliyor. BIST Katılım 100'ün hiçbir yerde tarihsel serisi
yok. Onun T-2'si TradingView'ın son bar özetinden (kapanış eksi günlük
fark) tamamlanıyor; bar günü seçtiğimiz günle aynı değilse ya da kapanış
tutmuyorsa dokunulmuyor, yerel geçmişe düşülüyor. TradingView'ın BIST
verisi 15 dk gecikmeli akış: seans açıkken "kapanış" alanı gün içi
fiyattır, bu yüzden oradan ASLA seviye alınmıyor, yalnız önceki kapanış
alınıyor. Değerleri XU100 üzerinde çapraz doğrulandı: TradingView'ın
önceki kapanışı EVDS'in T-2 değeriyle birebir aynı (14501.49).

NOT (ENDEKSLER): Yurt dışı üç endeksin resmi kaynağı kapalı — S&P DJI
sitesi istekleri 403'le kesiyor, Euronext AJAX yanıtlarını AES ile
şifreliyor, FRED'in fredgraph.csv'si bot korumasına takılıyor. Üçünü de
günlük kapanış olarak veren FT grafik ucu kullanıldı; değerleri
Euronext'in kendi serisiyle (ELECP) ve FRED'in SP500 serisiyle
karşılaştırıp birebir aynı çıktığı görüldü.

Her gösterge (deger, ISO tarih, onceki_deger) döndürür; onceki_deger T-2
gününün değeridir, yani üst bardaki değişim T-1'in günlük değişimidir.
"""

import datetime
import io
import re
import xml.etree.ElementTree as ET
import zipfile

import requests

UA = {"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")}
ONS_GRAM = 31.1034768
GERI_GUN = 12        # TCMB arşivinde tatil/hafta sonu için geriye yürüme payı


def _tr(x, ondalik=2):
    """Türkçe sayı biçimi: binlik '.', ondalık ','."""
    s = f"{x:,.{ondalik}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _get(url, sure=20, **kw):
    r = requests.get(url, headers=UA, timeout=sure, **kw)
    r.raise_for_status()
    return r


def _iso(ham):
    """Kaynaklardan gelen tarihi YYYY-AA-GG'ye çevirir; olmazsa '' döner."""
    ham = (ham or "").strip()
    # Not: euribor-rates.eu tarihleri AA/GG/YYYY yazıyor, bu yüzden eğik
    # bölülü biçimde önce ay gelir.
    for kalip in ("%Y-%m-%d", "%d.%m.%Y", "%d-%m-%Y", "%m-%d-%Y", "%m/%d/%Y"):
        try:
            return datetime.datetime.strptime(ham[:10], kalip).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def bugun():
    """TR saatiyle bugün (GitHub Actions UTC çalışıyor)."""
    return (datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(hours=3)).date()


def t1_gunu(veri_tarihi=None):
    """Fon veri tarihi T -> piyasa göstergelerinin bakılacağı son gün (T-1).

    Takvim günü olarak bir gün geri gider; hafta sonu/tatil ise kaynaklar
    zaten o güne kadarki SON gözlemi verdiği için doğru güne oturur.
    """
    try:
        t = datetime.date.fromisoformat(veri_tarihi)
    except (TypeError, ValueError):
        t = bugun()
    return t - datetime.timedelta(days=1)


def _sec(dizi, son_tarih):
    """Tarihe göre artan [(iso, deger)] listesinden T-1 ve bir öncesini seçer.

    -> (deger, iso_tarih, onceki_deger) ya da None
    """
    uygun = sorted(d for d in dizi if d[0] and d[0] <= son_tarih)
    if not uygun:
        return None
    return uygun[-1][1], uygun[-1][0], (uygun[-2][1] if len(uygun) > 1 else None)


def _sec_endeks(dizi, son_tarih):
    """_sec gibi, ama boş dönmez: T-1'e kadar gözlem yoksa en yenisine düşer.

    BIST günlük endeks dosyasının arşivi yok, yalnız son işlem gününü
    veriyor. TEFAS'ın veri tarihi (T) bir gün geri kaldığında T-1'e ait bir
    gözlem hiç bulunamıyor ve kutu bomboş kalıyordu. Endeks kutuları hep
    KAPANIŞ gösterdiği için (üst bardaki canlı spot riski burada yok)
    T-1'i geçen bir kapanışa düşmek sakıncasız. Günlük akışta devreye
    girmez: cron saatinde günlük dosya zaten T-1'i taşır.
    """
    secim = _sec(dizi, son_tarih)
    if secim or not dizi:
        return secim
    sirali = sorted(d for d in dizi if d[0])
    if not sirali:
        return None
    return (sirali[-1][1], sirali[-1][0],
            sirali[-2][1] if len(sirali) > 1 else None)


# ------------------------------ kaynaklar ------------------------------

def _kur_ayikla(icerik):
    """TCMB kur bülteni XML'i -> ({"USDTRY": deger, "EURTRY": deger}, iso tarih)"""
    kok = ET.fromstring(icerik)
    out = {}
    for cur in kok.findall("Currency"):
        kod = cur.get("CurrencyCode")
        if kod not in ("USD", "EUR"):
            continue
        try:
            out[f"{kod}TRY"] = float((cur.findtext("ForexSelling") or "").strip())
        except ValueError:
            pass
    return out, _iso(kok.get("Tarih", ""))


def tcmb_kurlar(son_tarih):
    """T-1 ve bir önceki iş gününün TCMB kur bülteni.

    Günlük bülten yalnızca kendi gününü verdiği için arşivde geriye doğru
    yürüyüp iki bülten buluruz.

    -> {"USDTRY": (deger, iso_tarih, onceki), ...}
    """
    bulunan = []
    g = datetime.date.fromisoformat(son_tarih)
    for _ in range(GERI_GUN):
        url = f"https://www.tcmb.gov.tr/kurlar/{g:%Y%m}/{g:%d%m%Y}.xml"
        try:
            kur, tarih = _kur_ayikla(_get(url, sure=10).content)
        except (requests.RequestException, ET.ParseError):
            kur = None
        if kur:
            bulunan.append((tarih or g.isoformat(), kur))
            if len(bulunan) == 2:
                break
        g -= datetime.timedelta(days=1)

    if not bulunan:
        return {}
    tarih, guncel = bulunan[0]
    onceki = bulunan[1][1] if len(bulunan) > 1 else {}
    return {k: (v, tarih, onceki.get(k)) for k, v in guncel.items()}


def altin_ons(son_tarih):
    """LBMA altın öğleden sonra fixing'i (XAU/USD) -> (deger, iso, onceki)."""
    try:
        d = _get("https://prices.lbma.org.uk/json/gold_pm.json").json()
    except (requests.RequestException, ValueError):
        return None
    dizi = []
    for k in d or []:
        try:
            dizi.append((_iso(k.get("d")), float(k["v"][0])))
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    return _sec(dizi, son_tarih)


def sofr(son_tarih):
    """-> (deger, iso_tarih, onceki)"""
    try:
        d = _get("https://markets.newyorkfed.org/api/rates/secured/sofr/"
                 "last/10.json").json()
    except (requests.RequestException, ValueError):
        return None
    dizi = []
    for r in d.get("refRates") or []:
        try:
            dizi.append((_iso(r.get("effectiveDate")), float(r["percentRate"])))
        except (TypeError, ValueError, KeyError):
            continue
    return _sec(dizi, son_tarih)


def euribor_1a(son_tarih):
    """Önce günlük değer; olmazsa ECB'nin aylık ortalaması.

    -> (deger, iso_tarih, onceki, etiket)
    """
    try:
        h = _get("https://www.euribor-rates.eu/en/current-euribor-rates/"
                 "1/euribor-rate-1-month/").text
        dizi = [(_iso(g), float(v)) for g, v in re.findall(
            r'(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})[^%]{0,120}?'
            r'(-?\d+\.\d{2,3})\s*%', h)]
        secim = _sec(dizi, son_tarih)
        if secim:
            return secim + ("günlük",)
    except (requests.RequestException, ValueError):
        pass
    try:
        t = _get("https://data-api.ecb.europa.eu/service/data/FM/"
                 "M.U2.EUR.RT.MM.EURIBOR1MD_.HSTA"
                 "?lastNObservations=3&format=csvdata").text.strip().split("\n")
        bas = t[0].split(",")
        dizi = []
        for satir in t[1:]:
            b = dict(zip(bas, satir.split(",")))
            # aylık seri: ayın son gününü tarih say ki T-1 filtresi çalışsın
            dizi.append((b.get("TIME_PERIOD", "") + "-28", float(b["OBS_VALUE"])))
        secim = _sec(dizi, son_tarih)
        if secim:
            return secim[0], secim[1][:7], secim[2], "aylık ort."
    except (requests.RequestException, ValueError, KeyError, IndexError):
        pass
    return None


# --------------------------------- EVDS ---------------------------------

EVDS_UC = "https://evds3.tcmb.gov.tr/igmevdsms-dis/fe"
EVDS_TLREF = "TP.BISTTLREF.ORAN"      # BIST TLREF gecelik referans oranı
EVDS_AOFM = "TP.APIFON4"              # TCMB ağırlıklı ort. fonlama maliyeti
EVDS_TUFE = "TP.TUKFIY2025.GENEL"     # TÜFE genel endeks (2025=100), aylık
AYLAR = ("Oca", "Şub", "Mar", "Nis", "May", "Haz",
         "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")


def _evds_diziler(kodlar, son_tarih, gun_sayisi=30):
    """EVDS 3'ten ham seriler (anahtar gerekmez) -> {seri_kodu: [(iso, deger)]}"""
    bitis = datetime.date.fromisoformat(son_tarih)
    baslangic = bitis - datetime.timedelta(days=gun_sayisi)
    govde = {
        "type": "json",
        "series": "-".join(kodlar),
        "aggregationTypes": "-".join(["avg"] * len(kodlar)),
        "formulas": "-".join(["0"] * len(kodlar)),
        "startDate": f"{baslangic:%d-%m-%Y}",
        "endDate": f"{bitis:%d-%m-%Y}",
        "frequency": "1",
        "decimalSeperator": ".",
        "decimal": "6",
        "dateFormat": "1",
        "lang": "TR",
        "yon": "asc",
        "sira": "tarih",
        "ozelFormuller": [],
        "groupSeperator": False,
        "isRaporSayfasi": False,
    }
    try:
        d = requests.post(EVDS_UC, json=govde,
                          headers={**UA, "Accept": "application/json"},
                          timeout=25).json()
        kayitlar = d["items"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return {}

    out = {}
    for kod in kodlar:
        alan = kod.replace(".", "_")
        dizi = []
        for k in kayitlar:
            ham = k.get(alan)
            if ham in (None, "", "null"):
                continue
            try:
                dizi.append((_evds_tarih(k), float(ham)))
            except (TypeError, ValueError):
                continue
        if dizi:
            out[kod] = dizi
    return out


def evds_seriler(kodlar, son_tarih, gun_sayisi=30):
    """Serilerin T-1 ve bir önceki gözlemi -> {seri_kodu: (deger, iso, onceki)}"""
    return {kod: secim
            for kod, dizi in _evds_diziler(kodlar, son_tarih, gun_sayisi).items()
            if (secim := _sec(dizi, son_tarih))}


def _evds_tarih(kayit):
    """EVDS kaydının tarihi. UNIXTIME (TR gece yarısı) varsa onu kullanır."""
    ham = kayit.get("UNIXTIME")
    if isinstance(ham, dict):
        ham = ham.get("$numberLong")
    try:
        an = datetime.datetime.fromtimestamp(int(ham) + 3 * 3600,
                                             datetime.timezone.utc)
        return an.strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        return _iso(kayit.get("Tarih"))


def tufe_yillik(son_tarih):
    """Yıllık TÜFE değişimi -> (yuzde, "Tem 2026") ya da None.

    TÜİK endeksi 2025=100'e bazladı; eski TP.FG.J0 serisi arşive alınıp
    01-2026'da kesildi, güncel seri TP.TUKFIY2025.GENEL. Aylık yayınlandığı
    için yıllık değişim son gözlem ile 12 ay öncesi karşılaştırılarak
    hesaplanıyor; EVDS aylık seride UNIXTIME vermediğinden tarih AA-YYYY
    olarak ayrıştırılıyor.
    """
    bitis = datetime.date.fromisoformat(son_tarih)
    govde = {
        "type": "json", "series": EVDS_TUFE, "aggregationTypes": "avg",
        "formulas": "0", "startDate": f"01-01-{bitis.year - 2}",
        "endDate": f"{bitis:%d-%m-%Y}", "frequency": "5",
        "decimalSeperator": ".", "decimal": "6", "dateFormat": "1",
        "lang": "TR", "yon": "asc", "sira": "tarih", "ozelFormuller": [],
        "groupSeperator": False, "isRaporSayfasi": False,
    }
    try:
        d = requests.post(EVDS_UC, json=govde,
                          headers={**UA, "Accept": "application/json"},
                          timeout=25).json()
        kayitlar = d["items"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None

    alan = EVDS_TUFE.replace(".", "_")
    dizi = []
    for k in kayitlar:
        ham = k.get(alan)
        if ham in (None, "", "null"):
            continue
        try:
            ay, yil = (k.get("Tarih") or "").split("-")
            dizi.append((int(yil), int(ay), float(ham)))
        except (TypeError, ValueError):
            continue

    dizi.sort()
    if len(dizi) < 13:
        return None
    yil, ay, endeks = dizi[-1]
    onceki = dizi[-13][2]
    if not onceki:
        return None
    return (endeks / onceki - 1) * 100, f"{AYLAR[ay - 1]} {yil}"


# ------------------------------- TLREFK -------------------------------
# Borsa İstanbul veri dosyalarını /datum/ dizininden yayınlıyor; dizin
# yapısı borsaistanbul.com/files/DataFilePaths.zip içindeki tabloda.
BIST_DATUM = "https://www.borsaistanbul.com/datum/"
TLREFK_ARSIV = BIST_DATUM + "TLREFKORANI_D.zip"   # tüm geçmiş (UTF-16, ;)
TLREFK_GUNLUK = BIST_DATUM + "tlrefkorani.csv"    # yalnızca son gün


def _tlrefk_satirlar(metin):
    """BIST oran CSV'sinden [(iso_tarih, deger)] üretir.

    Biçim: TARIH;AD;INGILIZCE ADI;KOD;ISIN;DEGER;REPO AOF;ISLEM HACMI
    Tarih GG/AA/YYYY — _iso() eğik bölülü tarihte euribor'un AA/GG/YYYY
    biçimini varsaydığı için burada açıkça ayrıştırıyoruz.
    """
    dizi = []
    for satir in metin.splitlines():
        parca = satir.split(";")
        if len(parca) < 6 or parca[3].strip() != "TLREFK":
            continue
        try:
            gun = datetime.datetime.strptime(parca[0].strip(), "%d/%m/%Y").date()
            dizi.append((gun.isoformat(), float(parca[5].strip())))
        except ValueError:
            continue
    return dizi


def tlrefk(son_tarih):
    """TLREFK (TL Gecelik Katılım Referans Getiri Oranı) -> (deger, iso, onceki).

    İki dosya birleştirilir: arşiv zip'i tüm geçmişi verir ama günlük
    dosyanın bir gün gerisinden gelir; günlük CSV en taze günü verir ama
    tek satırdır. Birleşince hem T-1 kesin yakalanır hem de T-2 (değişim
    için) elde olur. Günlük dosya T-1'den yeniyse _sec() zaten eler.
    """
    dizi = {}

    try:
        ham = _get(TLREFK_ARSIV, sure=30).content
        with zipfile.ZipFile(io.BytesIO(ham)) as z:
            dizi.update(_tlrefk_satirlar(z.read(z.namelist()[0]).decode("utf-16")))
    except (requests.RequestException, zipfile.BadZipFile,
            UnicodeDecodeError, IndexError, KeyError):
        pass

    try:
        dizi.update(_tlrefk_satirlar(_get(TLREFK_GUNLUK).text))
    except requests.RequestException:
        pass

    return _sec(list(dizi.items()), son_tarih) if dizi else None


def _kutu(anahtar, ad, veri, alt, ondalik=2, onek="", sonek="",
          puan=False, yuzde=False, yan=""):
    """Bir üst bar/endeks kutusu. veri: (deger, iso_tarih, onceki) ya da None.

    puan  -> değişim yüzde değil puan farkı olarak yazılır (oran göstergeleri)
    yuzde -> değişim yalnız yüzde olarak yazılır (endeksler; puan farkı
             endeks seviyesinde okunaklı bir bilgi taşımıyor)
    yan   -> değerin hemen yanına küçük puntoyla giren ikinci rakam
    """
    deger, tarih, onceki = veri if veri else (None, "", None)
    return {
        "anahtar": anahtar, "ad": ad,
        "deger": "—" if deger is None else onek + _tr(deger, ondalik) + sonek,
        "alt": alt if deger is not None else (alt or "veri yok"),
        "sayi": deger, "tarih": tarih, "onceki": onceki,
        "ondalik": ondalik, "onek": onek, "sonek": sonek,
        "puan": puan, "yuzde": yuzde, "yan": yan if deger is not None else "",
    }


# ------------------------------ endeksler ------------------------------
# Fon tablosunun hemen üstündeki pay endeksi şeridi. Oranlar gibi bunlar da
# T-1 kapanışıdır; kaynaklar endeks başına ayrı çünkü beşini birden veren
# ücretsiz tek bir uç yok.
BIST_ENDEKS = BIST_DATUM + "PayEndeksleri.zip"   # tüm BIST pay endeksleri
BIST_ENDEKS_CSV = "FiyatEndeksleri_PriceIndices.csv"
# BIST 100'ün tarihsel kapanışı: "(PRICE INDICES) BIST-100 (XU100), According
# to Closing Price". EVDS bir iş günü gecikmeli geliyor, o yüzden arşiv olarak
# kullanılıp günlük dosyayla birleştiriliyor (TLREFK'deki kalıbın aynısı).
EVDS_XU100 = "TP.MK.F.BILESIK"
TV_TARAYICI = "https://scanner.tradingview.com/turkey/scan"
FT_SERI = "https://markets.ft.com/data/chartapi/series"
FT_XID = {"SPX": 575769,             # S&P 500
          "SPXSHRH": 6638201,        # S&P 500 Shariah
          "SPXENRJ": 588248,         # S&P 500 Energy Sector (SP500-10)
          "NDXT": 4239077,           # NASDAQ-100 Technology Sector
          "ELECP": 1011373938,       # EN Electrification (Euronext Amsterdam)
          "GOLD": 1045492}           # COMEX Gold, ön ay vadeli (GC.1:CMX)


def bist_endeksleri(son_tarih, kodlar=("XU100", "XK100")):
    """BIST pay endekslerinin kapanışı -> {kod: (deger, iso_tarih, None)}.

    İki kaynak birleşiyor: EVDS'teki tarihsel BIST 100 serisi arşivi verir
    ama bir iş günü geriden gelir; BIST'in günlük dosyası en taze kapanışı
    verir ama tek satırdır ve arşivi yoktur. Birleşince T-1 ve T-2 birlikte
    yakalanır. BIST Katılım 100'ün hiçbir yerde tarihsel serisi yayınlanmıyor
    (EVDS'te yok, FT'de yok, BIST'in kendi arşiv dosyaları arasında yok); o
    kutunun T-2'si main.py'deki yerel geçmişten tamamlanır. Biçim:
    KAYIT SIRA;ENDEKS KODU;...;KUR TURU;TARIH;KAPANIS;ACILIS;EN DUSUK;EN YUKSEK
    Tarih GG/AA/YYYY. Dosya tek baytlık (cp1254), zip'in içinde iki CSV var:
    fiyat ve getiri endeksleri; bize fiyat endeksi lazım.
    """
    # Aynı gün iki kaynaktan da gelebildiği için tarihe göre tekilleştiriyoruz;
    # yoksa "önceki" değer günün kendisi çıkıp değişim sıfır görünüyordu.
    diziler = {}
    if "XU100" in kodlar:
        arsiv = _evds_diziler([EVDS_XU100], son_tarih).get(EVDS_XU100)
        if arsiv:
            diziler["XU100"] = dict(arsiv)

    try:
        ham = _get(BIST_ENDEKS, sure=30).content
        with zipfile.ZipFile(io.BytesIO(ham)) as z:
            metin = z.read(BIST_ENDEKS_CSV).decode("cp1254", "replace")
    except (requests.RequestException, zipfile.BadZipFile, KeyError,
            UnicodeDecodeError):
        metin = ""

    for satir in metin.splitlines():
        p = satir.split(";")
        if len(p) < 7 or p[1].strip() not in kodlar:
            continue
        try:
            gun = datetime.datetime.strptime(p[5].strip(), "%d/%m/%Y").date()
            deger = float(p[6].strip())
        except ValueError:
            continue
        diziler.setdefault(p[1].strip(), {})[gun.isoformat()] = deger

    out = {kod: secim for kod, dizi in diziler.items()
           if (secim := _sec_endeks(list(dizi.items()), son_tarih))}

    # BIST Katılım 100'ün tarihsel serisi hiçbir yerde yayınlanmıyor, yani
    # T-2 gelmiyor. TradingView'ın son bar özeti bunu kapatabiliyor; ama
    # yalnız barın günü seçtiğimiz günle AYNIYSA ve kapanışı da tutuyorsa
    # güveniyoruz. Seans açıkken bar bugünündür ve kapanış gün içi fiyattır:
    # o durumda koşul tutmaz, kutuya dokunulmaz.
    eksik = [kod for kod, (_, _, onceki) in out.items() if onceki is None]
    for kod, (bar, kapanis, onceki) in (tradingview_barlar(eksik)
                                        if eksik else {}).items():
        if kod not in out:
            continue
        deger, tarih, _ = out[kod]
        if bar == tarih and onceki and abs(kapanis - deger) <= abs(deger) * 1e-6:
            out[kod] = (deger, tarih, onceki)
    return out


def tradingview_barlar(kodlar):
    """TradingView tarayıcısı -> {kod: (bar_gunu_iso, kapanis, onceki_kapanis)}

    Son barın kapanışı, günlük değişimi ve bar zamanı geliyor; kapanış eksi
    change_abs bir önceki kapanışı verir. O günün TARİHİ gelmediği için
    tarihsel bir seri kurulamıyor, yalnız "önceki değer" olarak işe yarıyor.

    DİKKAT: seans açıkken (cron saati) bar BUGÜNÜN barıdır ve kapanış alanı
    gün içi 15 dk gecikmeli fiyattır. Bu yüzden çağıran taraf bar gününü
    mutlaka doğrulamalı — bkz. bist_endeksleri().
    """
    govde = {"symbols": {"tickers": [f"BIST:{k}" for k in kodlar],
                         "query": {"types": []}},
             "columns": ["close", "change_abs", "time"]}
    try:
        d = requests.post(TV_TARAYICI, json=govde, headers=UA, timeout=20).json()
        satirlar = d["data"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return {}

    out = {}
    for r in satirlar:
        try:
            kapanis, fark, an = r["d"]
            kod = r["s"].split(":")[-1]
            bar = datetime.datetime.fromtimestamp(
                int(an) + 3 * 3600, datetime.timezone.utc).strftime("%Y-%m-%d")
            out[kod] = (bar, float(kapanis), float(kapanis) - float(fark))
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    return out


def ft_endeks(xid, son_tarih, gun_sayisi=15):
    """FT grafik ucundan günlük kapanış serisi -> (deger, iso_tarih, onceki).

    xid: FT'nin iç kimliği (markets.ft.com/data/searchapi/searchsecurities
    ile bulunur; sembol değil bu kimlik isteniyor).
    """
    govde = {
        "days": gun_sayisi, "dataNormalized": False, "dataPeriod": "Day",
        "dataInterval": 1, "realtime": False, "yFormat": "0.###",
        "timeServiceFormat": "JSON", "returnDateType": "ISO8601",
        "elements": [{"Label": "a", "Type": "price", "Symbol": str(xid),
                      "OverlayIndicators": [], "Params": {}}],
    }
    try:
        d = requests.post(FT_SERI, json=govde, headers=UA, timeout=25).json()
        tarihler = d["Dates"]
        kapanis = next(cs["Values"] for e in d["Elements"]
                       for cs in e["ComponentSeries"] if cs["Type"] == "Close")
    except (requests.RequestException, ValueError, KeyError, TypeError,
            StopIteration):
        return None
    dizi = [(_iso(t), v) for t, v in zip(tarihler, kapanis) if v is not None]
    return _sec_endeks(dizi, son_tarih)


def endeksler(veri_tarihi=None):
    """Fon tablosunun üstündeki endeks şeridi -> topla() ile aynı kutu biçimi."""
    son = t1_gunu(veri_tarihi).isoformat()
    bist = bist_endeksleri(son)

    sirali = [
        ("XU100", "BIST 100", bist.get("XU100")),
        ("XK100", "BIST Katılım 100", bist.get("XK100")),
        ("SPX", "S&P 500", ft_endeks(FT_XID["SPX"], son)),
        ("SPXSHRH", "S&P 500 Shariah", ft_endeks(FT_XID["SPXSHRH"], son)),
        ("SPXENRJ", "S&P 500 Energy", ft_endeks(FT_XID["SPXENRJ"], son)),
        ("NDXT", "Nasdaq-100 Tech", ft_endeks(FT_XID["NDXT"], son)),
        ("ELECP", "EN Electrification", ft_endeks(FT_XID["ELECP"], son)),
    ]
    # Kutunun altında tarih yazmıyoruz (üst bardaki gibi); raporun T-1
    # gününü altbilgi zaten söylüyor. T-1'e ait gözlem hiç bulunamayıp en
    # yeni kapanışa düşülen durum pratikte yalnız geçmiş bir tarih için
    # rapor üretilirse görülür (bkz. _sec_endeks ve README).
    return [_kutu(anahtar, ad, veri, "" if veri else "veri bulunamadı",
                  2, yuzde=True)
            for anahtar, ad, veri in sirali]


def topla(veri_tarihi=None):
    """Üst bar verilerini T-1 kapanışıyla toplar.

    veri_tarihi: fon verisinin tarihi (T, ISO). Boşsa bugün varsayılır.

    -> [{"anahtar","ad","deger","alt","sayi","tarih","onceki",
         "ondalik","onek","sonek","puan"}]
    """
    son = t1_gunu(veri_tarihi).isoformat()

    kur = tcmb_kurlar(son)
    usd = kur.get("USDTRY")
    eur = kur.get("EURTRY")
    ons = altin_ons(son)
    ons_etiket = "USD · LBMA fixing"
    if not ons:
        # LBMA bazen (Cloudflare) 403 veriyor; o durumda FT'deki COMEX ön ay
        # vadeli altın kapanışı kullanılır (spota göre küçük vade farkı olur).
        ons = ft_endeks(FT_XID["GOLD"], son)
        ons_etiket = "USD · COMEX vadeli"
    s = sofr(son)
    e = euribor_1a(son)
    evds = evds_seriler([EVDS_TLREF, EVDS_AOFM], son)
    tufe = tufe_yillik(son)
    katilim = tlrefk(son)                       # asıl gösterge
    oran = katilim or evds.get(EVDS_TLREF)      # TLREFK çekilemezse TLREF
    oran_ad = "TLREFK" if katilim else "TLREF"
    aofm = evds.get(EVDS_AOFM)

    gram = None
    if ons and usd:
        onceki = (ons[2] * usd[2] / ONS_GRAM
                  if ons[2] is not None and usd[2] is not None else None)
        gram = (ons[0] * usd[0] / ONS_GRAM, ons[1], onceki)

    # TLREFK kutusunda oranın yanına enflasyondan arındırılmış hali de
    # giriyor: basit fark (TLREFK - yıllık TÜFE), bileşik Fisher değil.
    # TÜFE aylık yayınlandığı için hangi aya ait olduğu alt satırda yazar.
    reel_yan, reel_alt = "", ""
    if oran and tufe:
        fark = oran[0] - tufe[0]
        reel_yan = f"· reel {'+' if fark >= 0 else ''}{_tr(fark, 2)} puan"
        reel_alt = f"TÜFE %{_tr(tufe[0], 2)} · {tufe[1]}"

    # Alt satırlarda tarih yazmıyoruz; veri tarihi raporun başlığında.
    yok = "veri bulunamadı"
    return [
        _kutu(oran_ad, oran_ad, oran, reel_alt if oran else yok, 2,
              sonek="%", puan=True, yan=reel_yan),
        _kutu("AOFM", "TCMB AOFM", aofm, "" if aofm else yok, 2, sonek="%", puan=True),
        _kutu("USDTRY", "USD/TRY", usd, "", 4),
        _kutu("EURTRY", "EUR/TRY", eur, "", 4),
        _kutu("XAUUSD", "ALTIN ons", ons, ons_etiket if ons else "",
              2, onek="$"),
        _kutu("XAUTRY", "ALTIN gram", gram, "TRY · ons×USD/TRY" if gram else "",
              2, sonek=" ₺"),
        _kutu("SOFR", "SOFR", s, "", 2, sonek="%", puan=True),
        # Vade (1 ay) ve "günlük/aylık ort." etiketi kutuda yazmıyor;
        # kaynak ve vade README'de. Oranlar iki haneli.
        _kutu("EURIBOR", "EURIBOR", e[:3] if e else None, "", 2,
              sonek="%", puan=True),
    ]


if __name__ == "__main__":
    import sys
    hedef = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"Piyasa göstergeleri — T-1: {t1_gunu(hedef)}\n")
    for k in topla(hedef) + endeksler(hedef):
        onceki = "" if k["onceki"] is None else f"   (önceki {k['onceki']})"
        print(f"{k['ad']:<19} {k['deger']:>14}   {k['tarih'] or '—':<12}"
              f"{k['alt']}{onceki}")
