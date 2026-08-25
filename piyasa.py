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
    ALTIN ons        -> LBMA altın öğleden sonra fixing'i (gold_pm.json)
    ALTIN gram TL    -> ons * USDTRY / 31.1034768  (aynı günün ikisinden)
    SOFR             -> New York FED resmi API
    EURIBOR 1A       -> euribor-rates.eu (günlük); yedek: ECB (aylık ort.)
    TLREF, AOFM      -> TCMB EVDS 3 (evds3.tcmb.gov.tr/igmevdsms-dis/fe)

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


def evds_seriler(kodlar, son_tarih, gun_sayisi=30):
    """EVDS 3'ten serilerin T-1 ve bir önceki gözlemini çeker (anahtar gerekmez).

    -> {seri_kodu: (deger, iso_tarih, onceki)}
    """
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
        secim = _sec(dizi, son_tarih)
        if secim:
            out[kod] = secim
    return out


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
    s = sofr(son)
    e = euribor_1a(son)
    evds = evds_seriler([EVDS_TLREF, EVDS_AOFM], son)
    katilim = tlrefk(son)                       # asıl gösterge
    oran = katilim or evds.get(EVDS_TLREF)      # TLREFK çekilemezse TLREF
    oran_ad = "TLREFK" if katilim else "TLREF"
    aofm = evds.get(EVDS_AOFM)

    gram = None
    if ons and usd:
        onceki = (ons[2] * usd[2] / ONS_GRAM
                  if ons[2] is not None and usd[2] is not None else None)
        gram = (ons[0] * usd[0] / ONS_GRAM, ons[1], onceki)

    def kutu(anahtar, ad, veri, alt, ondalik=2, onek="", sonek="", puan=False):
        """veri: (deger, iso_tarih, onceki) üçlüsü ya da None."""
        deger, tarih, onceki = veri if veri else (None, "", None)
        return {
            "anahtar": anahtar, "ad": ad,
            "deger": "—" if deger is None else onek + _tr(deger, ondalik) + sonek,
            "alt": alt if deger is not None else (alt or "veri yok"),
            "sayi": deger, "tarih": tarih, "onceki": onceki,
            "ondalik": ondalik, "onek": onek, "sonek": sonek, "puan": puan,
        }

    # Alt satırlarda tarih yazmıyoruz; veri tarihi raporun başlığında.
    yok = "veri bulunamadı"
    return [
        kutu(oran_ad, oran_ad, oran, "" if oran else yok, 2, sonek="%", puan=True),
        kutu("AOFM", "TCMB AOFM", aofm, "" if aofm else yok, 2, sonek="%", puan=True),
        kutu("USDTRY", "USD/TRY", usd, "", 4),
        kutu("EURTRY", "EUR/TRY", eur, "", 4),
        kutu("XAUUSD", "ALTIN ons", ons, "USD · LBMA fixing" if ons else "",
             2, onek="$"),
        kutu("XAUTRY", "ALTIN gram", gram, "TRY · ons×USD/TRY", 2, sonek=" ₺"),
        kutu("SOFR", "SOFR", s, "", 2, sonek="%", puan=True),
        # Vade (1 ay) ve "günlük/aylık ort." etiketi kutuda yazmıyor;
        # kaynak ve vade README'de. Oranlar iki haneli.
        kutu("EURIBOR", "EURIBOR", e[:3] if e else None, "", 2,
             sonek="%", puan=True),
    ]


if __name__ == "__main__":
    import sys
    hedef = sys.argv[1] if len(sys.argv) > 1 else None
    print(f"Piyasa göstergeleri — T-1: {t1_gunu(hedef)}\n")
    for k in topla(hedef):
        onceki = "" if k["onceki"] is None else f"   (önceki {k['onceki']})"
        print(f"{k['ad']:<14} {k['deger']:>14}   {k['tarih'] or '—':<12}"
              f"{k['alt']}{onceki}")
