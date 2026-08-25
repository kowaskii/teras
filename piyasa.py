#!/usr/bin/env python3
"""
Üst bar için piyasa göstergeleri.

Her fonksiyon başarısız olursa None döner; rapor yine de basılır.
Kaynaklar (hepsi anahtarsız, aksi belirtilmedikçe):
    USDTRY / EURTRY  -> TCMB günlük kur bülteni (today.xml)
    ALTIN ons        -> api.gold-api.com (XAU/USD)
    ALTIN gram TL    -> ons * USDTRY / 31.1034768  (hesaplanır)
    SOFR             -> New York FED resmi API
    EURIBOR 3A       -> euribor-rates.eu (günlük); yedek: ECB (aylık ort.)
    TLREF, AOFM      -> TCMB EVDS  ** ücretsiz API anahtarı gerekir **
                        EVDS_ANAHTAR ortam değişkenine yazılır.
"""

import os
import re
import xml.etree.ElementTree as ET

import requests

UA = {"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")}
ONS_GRAM = 31.1034768


def _tr(x, ondalik=2):
    """Türkçe sayı biçimi: binlik '.', ondalık ','."""
    s = f"{x:,.{ondalik}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=20, **kw)
    r.raise_for_status()
    return r


def tcmb_kurlar():
    """-> {"USDTRY": (deger, tarih), "EURTRY": (deger, tarih)}"""
    try:
        kok = ET.fromstring(_get("https://www.tcmb.gov.tr/kurlar/today.xml").content)
    except (requests.RequestException, ET.ParseError):
        return {}
    tarih = kok.get("Tarih", "")
    out = {}
    for cur in kok.findall("Currency"):
        kod = cur.get("CurrencyCode")
        if kod not in ("USD", "EUR"):
            continue
        ham = (cur.findtext("ForexSelling") or "").strip()
        try:
            out[f"{kod}TRY"] = (float(ham), tarih)
        except ValueError:
            pass
    return out


def altin_ons():
    """XAU/USD -> (deger, tarih)"""
    try:
        d = _get("https://api.gold-api.com/price/XAU").json()
        return float(d["price"]), (d.get("updatedAt") or "")[:10]
    except (requests.RequestException, ValueError, KeyError):
        return None


def sofr():
    try:
        d = _get("https://markets.newyorkfed.org/api/rates/secured/sofr/last/1.json").json()
        r = d["refRates"][0]
        return float(r["percentRate"]), r.get("effectiveDate", "")
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None


def euribor_3a():
    """Önce günlük değer; olmazsa ECB'nin aylık ortalaması."""
    try:
        h = _get("https://www.euribor-rates.eu/en/current-euribor-rates/"
                 "2/euribor-rate-3-months/").text
        m = re.findall(r'(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})[^%]{0,120}?'
                       r'(-?\d+\.\d{2,3})\s*%', h)
        if m:
            g, deger = m[0]
            return float(deger), g, "günlük"
    except (requests.RequestException, ValueError):
        pass
    try:
        t = _get("https://data-api.ecb.europa.eu/service/data/FM/"
                 "M.U2.EUR.RT.MM.EURIBOR3MD_.HSTA"
                 "?lastNObservations=1&format=csvdata").text.strip().split("\n")
        b = dict(zip(t[0].split(","), t[1].split(",")))
        return float(b["OBS_VALUE"]), b.get("TIME_PERIOD", ""), "aylık ort."
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None


def evds_seri(seri):
    """TCMB EVDS'ten tek serinin son değeri. Anahtar yoksa None."""
    anahtar = os.environ.get("EVDS_ANAHTAR", "").strip()
    if not anahtar:
        return None
    url = (f"https://evds2.tcmb.gov.tr/service/evds/series={seri}"
           f"&type=json&aggregationTypes=last&formulas=0&frequency=1")
    try:
        r = requests.get(url, headers={**UA, "key": anahtar}, timeout=20)
        d = r.json()
    except (requests.RequestException, ValueError):
        return None
    kayit = (d.get("items") or [])
    for k in reversed(kayit):
        for ad, ham in k.items():
            if ad in ("Tarih", "UNIXTIME") or ham in (None, "", "null"):
                continue
            try:
                return float(ham), k.get("Tarih", "")
            except (TypeError, ValueError):
                continue
    return None


def topla():
    """Üst bar verilerini toplar -> [{"ad","deger","alt"}] listesi."""
    kur = tcmb_kurlar()
    usd = kur.get("USDTRY")
    eur = kur.get("EURTRY")
    ons = altin_ons()
    s = sofr()
    e = euribor_3a()
    tlref = evds_seri("TP_TLREF")          # TLREF gecelik
    aofm = evds_seri("TP_APIFON4")         # TCMB ağırlıklı ort. fonlama maliyeti

    gram = None
    if ons and usd:
        gram = ons[0] * usd[0] / ONS_GRAM

    def kutu(ad, deger, alt, ondalik=2, onek="", sonek=""):
        if deger is None:
            return {"ad": ad, "deger": "—", "alt": alt or "veri yok"}
        return {"ad": ad, "deger": onek + _tr(deger, ondalik) + sonek, "alt": alt}

    yok = "EVDS anahtarı tanımlı değil"
    kutular = [
        kutu("TLREF", tlref[0] if tlref else None,
             tlref[1] if tlref else yok, 2, sonek="%"),
        kutu("TCMB AOFM", aofm[0] if aofm else None,
             aofm[1] if aofm else yok, 2, sonek="%"),
        kutu("USD/TRY", usd[0] if usd else None, usd[1] if usd else "", 4),
        kutu("EUR/TRY", eur[0] if eur else None, eur[1] if eur else "", 4),
        kutu("ALTIN ons", ons[0] if ons else None,
             f"USD · {ons[1]}" if ons else "", 2, onek="$"),
        kutu("ALTIN gram", gram, "TRY · ons×USD/TRY", 2, sonek=" ₺"),
        kutu("SOFR", s[0] if s else None, s[1] if s else "", 2, sonek="%"),
        kutu("EURIBOR 3A", e[0] if e else None,
             f"{e[1]} · {e[2]}" if e else "", 3, sonek="%"),
    ]
    return kutular


if __name__ == "__main__":
    for k in topla():
        print(f"{k['ad']:<14} {k['deger']:>14}   {k['alt']}")
