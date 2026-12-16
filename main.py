#!/usr/bin/env python3
"""
TEFAS Günlük Fon Raporu
-----------------------
Kuveyt Türk Portföy fonlarının AUM, tedavüldeki pay adedini, fiyat ve
yatırımcı sayısını; bunların bir önceki kayda göre değişimini (Δ), üst barda
piyasa göstergelerini ve altında pay endekslerini raporlar. Terminale basar,
istenirse mail atar.

Fon verisi -> /api/funds/fonBilgiGetir       (fiyat, AUM, tedavüldeki pay
                                              adedi, yatırımcı sayısı)
Veri tarihi -> /api/funds/fonFiyatBilgiGetir
Piyasa      -> piyasa.py (TCMB, NY FED, ECB, LBMA, EVDS 3)
Endeksler   -> piyasa.py (Borsa İstanbul, FT)

NOT: TEFAS API'si GEÇMİŞ veri vermiyor (tarih parametrelerini yok sayar).
Δ sütunları bu yüzden GECMIS_DOSYA'daki yerel kayıtla karşılaştırılarak
hesaplanır; ilk çalışmada kıyas verisi olmadığı için boş görünür.

Fon verileri raporun veri tarihine (T) aittir; üst bardaki piyasa
göstergeleri ve altındaki endeks şeridi ise T-1 gününün kapanış/fixing
değerleridir, kutulardaki değişim de T-1'in günlük değişimidir. Önceki
değerler kaynağın kendisinden gelir (bkz. piyasa.py); gelmezse
PIYASA_GECMIS_DOSYA'daki yerel kayıt yedek olarak kullanılır (BIST
endeksleri T-2'yi kaynaktan alamadığı için hep bu yedeği kullanır).

Mail için:  python3 main.py --mail
Ortam değişkenleri: SMTP_KULLANICI, SMTP_SIFRE, MAIL_ALICI
                    MAIL_CC (isteğe bağlı, bilgi alıcıları)
                    SMTP_SUNUCU (vars. smtp.gmail.com), SMTP_PORT (vars. 465)
Adres listeleri virgülle ayrılır: MAIL_ALICI="a@x.com, b@y.com"
"""

import json
import os
import re
import smtplib
import sys
import time
from email.message import EmailMessage

import requests

import piyasa

# ============================ AYARLAR ============================
# Raporda gruplar arasına belirgin bir ayırıcı çizgi girer.
FON_GRUPLARI = [
    ["KPC", "KU3", "KTJ", "KNJ", "KIK", "KLK", "KSR"],
    ["KLU", "KCV", "KZL", "KGM"],
]
FONLAR = [kod for grup in FON_GRUPLARI for kod in grup]

_KLASOR = os.path.dirname(os.path.abspath(__file__))
GECMIS_DOSYA = os.path.join(_KLASOR, "fon_gecmis.json")
PIYASA_GECMIS_DOSYA = os.path.join(_KLASOR, "piyasa_gecmis.json")
PIYASA_GECMIS_GUN = 30      # gösterge başına saklanacak kayıt sayısı
# ================================================================

ROOT = "https://www.tefas.gov.tr"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"),
    "Content-Type": "application/json;charset=UTF-8",
    "Accept": "application/json",
    "Referer": "https://www.tefas.gov.tr/",
    "Origin": "https://www.tefas.gov.tr",
    "X-Requested-With": "XMLHttpRequest",
}

session = requests.Session()
session.headers.update(HEADERS)

# ANSI renkler (terminal)
YESIL, KIRMIZI, SOLUK, KALIN, RESET = (
    "\033[32m", "\033[31m", "\033[90m", "\033[1m", "\033[0m")

# Kuveyt Türk kurumsal paleti (ana site turkuaz-yeşili #16A086 temel alındı)
KT_KOYU = "#00594A"     # başlık bandı
KT_ANA = "#16A086"      # vurgu
KT_ACIK = "#E9F5F2"     # üst bar zemini
KT_SERIT = "#F4FAF8"    # endeks şeridi zemini (üst barla tablo arası)
KT_CIZGI = "#CDE4DE"
KT_METIN = "#16252B"
KT_GRI = "#6B7C82"
KT_ROZET = "#0C6754"        # başlıktaki ekip rozeti (banttan bir tık açık)
KT_ROZET_METIN = "#BDE3D9"  # rozet yazısı: yumuşak nane
H_ARTI, H_EKSI = "#12805C", "#C0392B"


# ------------------------------ veri ------------------------------

DENEME = 4          # TEFAS anlık hata / boş yanıt verebiliyor; yeniden dene
BEKLE = 3           # saniye; her denemede katlanır (3, 6, 12)


def _post(endpoint, payload):
    """POST + yeniden deneme. Ağ/HTTP/JSON hatasında üstel beklemeyle tekrar
    dener; tüm denemeler biterse son hatayı fırlatır."""
    son_hata = None
    for i in range(DENEME):
        try:
            r = session.post(f"{ROOT}{endpoint}", json=payload, timeout=30)
            r.raise_for_status()
            body = r.json()
            return body.get("resultList") or body.get("data") or []
        except (requests.RequestException, ValueError) as e:
            son_hata = e
            if i < DENEME - 1:
                time.sleep(BEKLE * 2 ** i)
    raise son_hata


def _sayi(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


_AD_SIL = re.compile(r"\s*\((?:TL|HİSSE SENEDİ YOĞUN FON)\)", re.IGNORECASE)


def _ad_temizle(ad):
    """Fon adındaki bilgi taşımayan parantezleri atar.

    TEFAS unvanları "(TL)" ve "(HİSSE SENEDİ YOĞUN FON)" eklerini içeriyor;
    tabloda yer kaplıyorlar, ayırt edici bir bilgi vermiyorlar.
    """
    return re.sub(r"\s{2,}", " ", _AD_SIL.sub("", ad)).strip()


def fon_bilgi(kod):
    """Fiyat, AUM, tedavüldeki pay adedi ve yatırımcı sayısını tek çağrıda
    çeker."""
    # TEFAS bazen HTTP 200 ile boş liste ya da alanları null bir satır
    # döndürüyor (aynı fon bir sonraki denemede geliyor); bunu da yeniden dene.
    r = None
    for i in range(DENEME):
        rows = _post("/api/funds/fonBilgiGetir",
                     {"fonKodu": kod.upper(), "dil": "TR"})
        if rows and _sayi(rows[0].get("portBuyukluk")) is not None:
            r = rows[0]
            break
        if i < DENEME - 1:
            time.sleep(BEKLE * 2 ** i)
    if r is None:
        return None
    return {
        "ad": _ad_temizle(r.get("fonUnvan") or kod),
        "fiyat": _sayi(r.get("sonFiyat")),
        "buyukluk": _sayi(r.get("portBuyukluk")),
        "pay": _sayi(r.get("payAdet")),
        "yatirimci": _sayi(r.get("yatirimciSayi")),
    }


def veri_tarihi(kod):
    """fonBilgiGetir tarih döndürmüyor; son fiyat tarihini fiyat ucundan alır."""
    try:
        rows = _post("/api/funds/fonFiyatBilgiGetir",
                     {"fonKodu": kod.upper(), "dil": "TR", "periyod": 1})
    except requests.RequestException:
        return ""
    if not rows:
        return ""
    return max(rows, key=lambda x: x.get("tarih", "")).get("tarih", "")


# ---------------------- geçmiş kayıt (yerel) ----------------------

def gecmis_yukle():
    try:
        with open(GECMIS_DOSYA, encoding="utf-8") as f:
            veri = json.load(f)
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def gecmis_kaydet(gecmis):
    try:
        with open(GECMIS_DOSYA, "w", encoding="utf-8") as f:
            json.dump(gecmis, f, ensure_ascii=False, indent=1, sort_keys=True)
    except OSError as e:
        print(f"{KIRMIZI}[UYARI] Geçmiş kaydedilemedi: {e}{RESET}")


def _kayit_oku(v):
    """Kayıt: {"aum","fiyat","pay","yatirimci"}. Eski dosyalarda düz sayı (=aum).

    "pay" sonradan eklendi; onu içermeyen eski kayıtlarda None döner, o gün
    için pay Δ'sı boş kalır.
    """
    if isinstance(v, dict):
        return (_sayi(v.get("aum")), _sayi(v.get("fiyat")),
                _sayi(v.get("pay")), _sayi(v.get("yatirimci")))
    return _sayi(v), None, None, None


def onceki_kayit(gecmis, kod, tarih):
    """Verilen tarihten ÖNCEKİ en yakın kayıt
    -> (tarih, aum, fiyat, pay, yatirimci)"""
    kayitlar = gecmis.get(kod.upper(), {})
    onceki = [t for t in kayitlar if t < tarih]
    if not onceki:
        return None, None, None, None, None
    t = max(onceki)
    return (t,) + _kayit_oku(kayitlar[t])


# --------------------- piyasa geçmişi (yerel) ---------------------

def _json_yukle(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            veri = json.load(f)
        return veri if isinstance(veri, dict) else {}
    except (OSError, ValueError):
        return {}


def piyasa_delta(kutular):
    """Üst bar kutularına günlük değişimi ekler ("delta", "delta_pct").

    Önceki değer öncelikle kaynaktan gelir (kutu["onceki"]); vermeyen
    göstergeler için yerel geçmişteki en son eski kayda düşülür. Her
    çalışmada güncel değerler de kaydedilir.
    """
    gecmis = _json_yukle(PIYASA_GECMIS_DOSYA)
    bugun = piyasa.bugun().isoformat()

    for k in kutular:
        if k.get("sayi") is None:
            continue
        tarih = k.get("tarih") or bugun
        kayitlar = gecmis.setdefault(k["anahtar"], {})

        ref = k.get("onceki")
        if ref is None:
            eski = [t for t in kayitlar if t < tarih]
            if eski:
                ref = _sayi(kayitlar[max(eski)])
        if ref:
            k["delta"] = k["sayi"] - ref
            k["delta_pct"] = (k["sayi"] / ref - 1) * 100

        kayitlar[tarih] = round(k["sayi"], 6)
        for t in sorted(kayitlar)[:-PIYASA_GECMIS_GUN]:
            del kayitlar[t]

    try:
        with open(PIYASA_GECMIS_DOSYA, "w", encoding="utf-8") as f:
            json.dump(gecmis, f, ensure_ascii=False, indent=1, sort_keys=True)
    except OSError as e:
        print(f"{KIRMIZI}[UYARI] Piyasa geçmişi kaydedilemedi: {e}{RESET}")

    return kutular


def endeks_t1_kilitle(kutular, son_tarih):
    """Endeks kutularını T-1'e sabitler; yerel geçmiş daha tazeyse onu kullanır.

    Kaynak sıralaması: (1) kaynağın T-1'e kadarki en yeni gözlemi,
    (2) piyasa_gecmis.json'daki daha taze ama yine T-1'i geçmeyen kayıt,
    (3) hiçbiri yoksa piyasa._sec_endeks'in bıraktığı en yeni kapanış —
    o da kutunun altında tarihiyle görünür.

    (2) iki durumda iş görüyor: BIST Katılım 100'ün hiçbir yerde tarihsel
    serisi olmadığı için biriktirdiğimiz kayıt tek arşiv; ayrıca rapor
    BIST kapanışından (18:20 TR) sonra elle çalıştırılırsa günlük dosyada
    artık T'nin kapanışı olur ve kutu buradan T-1'e geri çekilir.
    """
    gecmis = _json_yukle(PIYASA_GECMIS_DOSYA)
    for k in kutular:
        kayitlar = gecmis.get(k["anahtar"], {})
        uygun = [t for t in kayitlar if t <= son_tarih]
        if not uygun:
            continue
        t = max(uygun)
        simdiki = k.get("tarih") or ""
        if simdiki and simdiki <= son_tarih and simdiki >= t:
            continue                      # kaynak zaten en az bu kadar taze
        sayi = _sayi(kayitlar[t])
        if sayi is None:
            continue
        # Değer değişti: kaynağın "önceki"si artık geçerli değil, günlük
        # değişimi piyasa_delta yerel geçmişten kursun.
        k.update(sayi=sayi, tarih=t, onceki=None, alt="",
                 deger=k["onek"] + _tr(sayi, k["ondalik"]) + k["sonek"])
    return kutular


# --------------------------- biçimleme ---------------------------

def _tr(x, ondalik=2):
    s = f"{x:,.{ondalik}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def _fmt_tl(x, isaretli=False):
    if x is None:
        return "—"
    s = ("+" if isaretli and x >= 0 else "") + _tr(x, 0)
    return s + " ₺"


def _fmt_adet(x, isaretli=False):
    if x is None:
        return "—"
    return ("+" if isaretli and x >= 0 else "") + _tr(x, 0)


def _fmt_pct(x):
    return "—" if x is None else ("+" if x >= 0 else "") + _tr(x, 2) + "%"


def _kutu_delta(k):
    """Üst bar kutusunun günlük değişimi -> "▲ +0,05 puan" gibi; yoksa ""."""
    d = k.get("delta")
    if d is None:
        return ""
    ok = "● " if d == 0 else ("▲ " if d > 0 else "▼ ")
    isaret = "+" if d > 0 else ""
    if k.get("puan"):        # oran göstergeleri: yüzde değil, puan farkı
        return f"{ok}{isaret}{_tr(d, k['ondalik'])} puan"
    if k.get("yuzde"):       # endeksler: puan farkı yerine yalnız yüzde
        return f"{ok}{_fmt_pct(k.get('delta_pct'))}"
    return (f"{ok}{isaret}{_tr(d, k['ondalik'])}{k['sonek']}"
            f" ({_fmt_pct(k.get('delta_pct'))})")


def _renk(x):
    if x is None or x == 0:
        return SOLUK
    return YESIL if x > 0 else KIRMIZI


def _html_renk(x):
    if x is None or x == 0:
        return KT_GRI
    return H_ARTI if x > 0 else H_EKSI


def _hucre(ham, deger, genislik):
    """Renk kodları görünür genişliği bozduğu için hizalamayı elle yapar."""
    return " " * max(0, genislik - len(ham)) + f"{_renk(deger)}{ham}{RESET}"


# ----------------------------- toplama -----------------------------

def rapor_hazirla():
    """-> (tarih, satirlar, kiyas_tarihi)"""
    gecmis = gecmis_yukle()
    tarih = ""
    satirlar = []

    grup_no = {kod: i for i, grup in enumerate(FON_GRUPLARI) for kod in grup}
    for kod in FONLAR:
        try:
            g = fon_bilgi(kod)
        except requests.RequestException as e:
            print(f"{KIRMIZI}[HATA] {kod}: {e}{RESET}")
            g = None
        if not g:
            satirlar.append({"kod": kod, "ad": "veri yok", "grup": grup_no[kod]})
            continue
        if not tarih:
            tarih = veri_tarihi(kod)
        satirlar.append({"kod": kod, "grup": grup_no[kod], **g})

    # İkinci tur: ilk turda alınamayanları kısa bir beklemeden sonra bir kez daha dene
    eksik = [s for s in satirlar if s.get("buyukluk") is None]
    if eksik:
        print(f"{SOLUK}Eksik fonlar yeniden deneniyor: "
              f"{', '.join(s['kod'] for s in eksik)}{RESET}")
        time.sleep(20)
        for s in eksik:
            try:
                g = fon_bilgi(s["kod"])
            except requests.RequestException as e:
                print(f"{KIRMIZI}[HATA] {s['kod']}: {e}{RESET}")
                g = None
            if g:
                if not tarih:
                    tarih = veri_tarihi(s["kod"])
                s.update(g)
    dolu = [s for s in satirlar if s.get("buyukluk") is not None]

    onceki_tarihler = set()
    for s in dolu:
        ot, o_aum, o_fiyat, o_pay, o_yat = onceki_kayit(gecmis, s["kod"],
                                                        tarih or "9999-99-99")
        s["onceki_tarih"] = ot
        if ot:
            onceki_tarihler.add(ot)
        # dört Δ da AYNI kıyas tarihine göre; satır içi tutarlı olsun
        if o_aum:
            s["aum_delta"] = s["buyukluk"] - o_aum
            s["aum_delta_pct"] = (s["buyukluk"] / o_aum - 1) * 100
        if o_pay and s.get("pay") is not None:
            s["pay_delta"] = s["pay"] - o_pay
            s["pay_delta_pct"] = (s["pay"] / o_pay - 1) * 100
        if o_fiyat and s.get("fiyat"):
            s["fiyat_delta_pct"] = (s["fiyat"] / o_fiyat - 1) * 100
        if o_yat and s.get("yatirimci") is not None:
            s["yat_delta"] = s["yatirimci"] - o_yat
            s["yat_delta_pct"] = (s["yatirimci"] / o_yat - 1) * 100

    if tarih and dolu:
        for s in dolu:
            gecmis.setdefault(s["kod"].upper(), {})[tarih] = {
                "aum": s["buyukluk"], "fiyat": s.get("fiyat"),
                "pay": s.get("pay"), "yatirimci": s.get("yatirimci")}
        gecmis_kaydet(gecmis)

    return tarih, satirlar, (min(onceki_tarihler) if onceki_tarihler else None)


# ---------------------------- terminal ----------------------------

def _deger_yazisi(k):
    """Kutunun değeri; varsa yanındaki ikinci rakamla birlikte."""
    return k["deger"] + (" " + k["yan"] if k.get("yan") else "")


def _kutu_izgara(kutular, sutun, genislik):
    """Kutuları ad / değer / değişim olmak üzere üç satır halinde basar."""
    for i in range(0, len(kutular), sutun):
        grup = kutular[i:i + sutun]
        print("  " + "".join(f"{k['ad']:<{genislik}}" for k in grup).rstrip())
        print("  " + "".join(f"{KALIN}{k['deger']}{RESET}"
                             + (f"{SOLUK} {k['yan']}{RESET}"
                                if k.get("yan") else "")
                             + " " * max(0, genislik - len(_deger_yazisi(k)))
                             for k in grup).rstrip())
        satir = ""
        for k in grup:
            ham = _kutu_delta(k) or "—"
            satir += (f"{_renk(k.get('delta'))}{ham}{RESET}"
                      + " " * max(0, genislik - len(ham)))
        print("  " + satir.rstrip())


def terminal_yaz(tarih, satirlar, kiyas, kutular, endeksler):
    W = (5, 26, 18, 16, 9, 9, 10, 10, 13, 12)
    cizgi = "  " + "-" * (sum(W) + len(W) - 1)
    ince = "  " + "·" * (sum(W) + len(W) - 1)

    baslik = f"  {KALIN}TEFAS Günlük Fon Raporu{RESET}"
    if tarih:
        baslik += f"   {SOLUK}(Veri tarihi: {tarih}){RESET}"
    print(baslik)

    # üst bar: piyasa göstergeleri, satır başına dört kutu
    print(cizgi)
    _kutu_izgara(kutular, 4, 26)
    # endeks şeridi: aynı ızgara (mailde daha küçük punto ile tek satır)
    if endeksler:
        print(ince)
        _kutu_izgara(endeksler, 4, 26)
    print(cizgi)

    print(f"  {'Kod':<{W[0]}} {'Fon Adı':<{W[1]}} {'AUM':>{W[2]}} {'AUM Δ':>{W[3]}} "
          f"{'Fiyat':>{W[4]}} {'Fiyat Δ':>{W[5]}} "
          f"{'Yatırımcı':>{W[6]}} {'Yatırımcı Δ':>{W[7]}} "
          f"{'Pay Adedi':>{W[8]}} {'Pay Δ':>{W[9]}}")
    print(cizgi)

    kalin_cizgi = "  " + "=" * (sum(W) + len(W) - 1)
    onceki_grup = None
    for s in satirlar:
        if onceki_grup is not None and s.get("grup") != onceki_grup:
            print(kalin_cizgi)
        onceki_grup = s.get("grup")
        ad = s["ad"]
        ad_kisa = (ad[:W[1] - 2] + "..") if len(ad) > W[1] else ad
        fiyat = s.get("fiyat")
        fiyat_s = _tr(fiyat, 2) if isinstance(fiyat, (int, float)) else "—"
        ad_d, pa_d, fi_d, ya_d = (s.get("aum_delta"), s.get("pay_delta"),
                                  s.get("fiyat_delta_pct"), s.get("yat_delta"))
        print(f"  {s['kod']:<{W[0]}} {ad_kisa:<{W[1]}} "
              f"{_fmt_tl(s.get('buyukluk')):>{W[2]}} "
              f"{_hucre(_fmt_tl(ad_d, True) if ad_d is not None else '—', ad_d, W[3])} "
              f"{fiyat_s:>{W[4]}} "
              f"{_hucre(_fmt_pct(fi_d), fi_d, W[5])} "
              f"{_fmt_adet(s.get('yatirimci')):>{W[6]}} "
              f"{_hucre(_fmt_adet(ya_d, True) if ya_d is not None else '—', ya_d, W[7])} "
              f"{_fmt_adet(s.get('pay')):>{W[8]}} "
              f"{_hucre(_fmt_adet(pa_d, True) if pa_d is not None else '—', pa_d, W[9])}")

    print(cizgi)
    print(f"  {SOLUK}" + (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır."
                          if kiyas else
                          "Δ için geçmiş kayıt yok; sonraki çalışmada dolacak.")
          + f"{RESET}")
    print(f"  {SOLUK}Üst bar ve endeksler T-1 ({piyasa.t1_gunu(tarih)}) "
          f"kapanışıdır · Kaynak: tefas.gov.tr, TCMB, Borsa İstanbul, "
          f"NY FED, ECB, LBMA, FT · Yatırım tavsiyesi değildir.{RESET}")


# ------------------------------ mail ------------------------------

FONT = "-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Arial,sans-serif"


def _ust_bar(kutular):
    """Piyasa göstergeleri: 4'lü tablo ızgarası (mail istemcisi uyumlu)."""
    hucreler = []
    for k in kutular:
        # Değişim satırı boş kalsa da yazılır ki kutular aynı yükseklikte
        # dursun; alt açıklama satırı ise yalnızca içeriği varsa yazılır —
        # boş bir satır kutunun altında gereksiz boşluk bırakıyordu.
        fark_html = (f'<div style="font-family:{FONT};font-size:10px;'
                     f'font-weight:700;color:{_html_renk(k.get("delta"))};'
                     f'margin-top:3px;white-space:nowrap;">'
                     f'{_kutu_delta(k) or "—"}</div>')
        alt_html = (f'<div style="font-family:{FONT};font-size:9px;'
                    f'color:{KT_GRI};margin-top:3px;">{k["alt"]}</div>'
                    if k["alt"] else "")
        # Değerin yanına giren ikinci rakam (TLREFK'de enflasyondan
        # arındırılmış hali); ana değerden ayrışsın diye küçük ve soluk.
        yan_html = (f'<span style="font-size:10px;font-weight:600;'
                    f'color:{KT_GRI};margin-left:5px;">{k["yan"]}</span>'
                    if k.get("yan") else "")
        hucreler.append(
            f'<td width="25%" style="padding:9px 14px 10px;vertical-align:top;'
            f'border-right:1px solid {KT_CIZGI};border-bottom:1px solid {KT_CIZGI};">'
            f'<div style="font-family:{FONT};font-size:9px;letter-spacing:.6px;'
            f'text-transform:uppercase;color:{KT_GRI};">{k["ad"]}</div>'
            f'<div style="font-family:{FONT};font-size:15px;font-weight:700;'
            f'color:{KT_KOYU};margin-top:2px;white-space:nowrap;">{k["deger"]}'
            f'{yan_html}</div>'
            f'{fark_html}{alt_html}</td>')
    satirlar = []
    for i in range(0, len(hucreler), 4):
        satirlar.append("<tr>" + "".join(hucreler[i:i + 4]) + "</tr>")
    return (f'<table cellpadding="0" cellspacing="0" width="100%" '
            f'style="border-collapse:collapse;background:{KT_ACIK};">'
            f'{"".join(satirlar)}</table>')


ENDEKS_SUTUN = 7        # şeritte satır başına kutu


def _endeks_bar(kutular):
    """Endeks şeridi: üst barla aynı ızgara, bir tık küçük punto.

    Satır başına ENDEKS_SUTUN kutu; son satır eksik kalırsa boş hücreyle
    tamamlanır ki sütun genişlikleri kaymasın.
    """
    if not kutular:
        return ""
    genislik = f"{100 / ENDEKS_SUTUN:.4f}%"
    hucreler = []
    for k in kutular:
        # "S&P 500" adı HTML'e girdiği için & kaçırılıyor.
        ad = k["ad"].replace("&", "&amp;")
        # Alt satır yalnız içeriği varsa yazılır (kaynak çöktüyse
        # "veri bulunamadı").
        alt_html = (f'<div style="font-family:{FONT};font-size:8px;'
                    f'color:{KT_GRI};margin-top:2px;white-space:nowrap;">'
                    f'{k["alt"]}</div>' if k["alt"] else "")
        hucreler.append(
            f'<td width="{genislik}" style="padding:7px 10px 8px;vertical-align:top;'
            f'border-right:1px solid {KT_CIZGI};border-bottom:1px solid {KT_CIZGI};">'
            f'<div style="font-family:{FONT};font-size:8px;letter-spacing:.5px;'
            f'text-transform:uppercase;color:{KT_GRI};white-space:nowrap;">{ad}</div>'
            f'<div style="font-family:{FONT};font-size:12px;font-weight:700;'
            f'color:{KT_KOYU};margin-top:2px;white-space:nowrap;">{k["deger"]}</div>'
            f'<div style="font-family:{FONT};font-size:9px;font-weight:700;'
            f'color:{_html_renk(k.get("delta"))};margin-top:2px;white-space:nowrap;">'
            f'{_kutu_delta(k) or "—"}</div>{alt_html}</td>')
    bos = (f'<td width="{genislik}" style="border-bottom:1px solid '
           f'{KT_CIZGI};">&nbsp;</td>')
    satirlar = []
    for i in range(0, len(hucreler), ENDEKS_SUTUN):
        grup = hucreler[i:i + ENDEKS_SUTUN]
        grup += [bos] * (ENDEKS_SUTUN - len(grup))
        satirlar.append("<tr>" + "".join(grup) + "</tr>")
    return (f'<table cellpadding="0" cellspacing="0" width="100%" '
            f'style="border-collapse:collapse;background:{KT_SERIT};">'
            f'{"".join(satirlar)}</table>')


def html_olustur(tarih, satirlar, kiyas, kutular, endeksler):
    th = (f"padding:9px 12px;text-align:right;font-family:{FONT};font-size:10px;"
          f"color:#EAF6F2;text-transform:uppercase;letter-spacing:.5px;"
          f"white-space:nowrap;background:{KT_KOYU};")
    td = (f"padding:9px 12px;border-bottom:1px solid {KT_CIZGI};"
          f"font-family:{FONT};font-size:12px;color:{KT_METIN};")
    num = td + "text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;"

    # Fon adı sütunu bilinçli olarak daha küçük puntoda; uzun TEFAS
    # unvanları satırı şişirmesin.
    td_ad = td.replace("font-size:12px", "font-size:10px") + "line-height:1.35;"

    sut = ["Kod", "Fon Adı", "AUM", "AUM Δ", "Fiyat", "Fiyat Δ",
           "Yatırımcı", "Yatırımcı Δ", "Pay Adedi", "Pay Δ"]
    bas = "".join(f'<th style="{th}{"text-align:left;" if i < 2 else ""}">{s}</th>'
                  for i, s in enumerate(sut))

    ayirici = (f'<tr><td colspan="{len(sut)}" style="padding:0;'
               f'border-top:3px solid {KT_KOYU};'
               f'border-bottom:1px solid {KT_CIZGI};'
               f'background:{KT_ACIK};height:8px;line-height:8px;'
               f'font-size:0;">&nbsp;</td></tr>')

    govde = []
    onceki_grup = None
    for i, s in enumerate(satirlar):
        if onceki_grup is not None and s.get("grup") != onceki_grup:
            govde.append(ayirici)
        onceki_grup = s.get("grup")
        zemin = "#FFFFFF" if i % 2 == 0 else "#F7FBFA"
        fiyat = s.get("fiyat")
        fiyat_s = _tr(fiyat, 2) if isinstance(fiyat, (int, float)) else "—"
        aum_d, aum_p = s.get("aum_delta"), s.get("aum_delta_pct")
        pay_d, pay_p = s.get("pay_delta"), s.get("pay_delta_pct")
        fi_p = s.get("fiyat_delta_pct")
        yat_d, yat_p = s.get("yat_delta"), s.get("yat_delta_pct")

        def alt(ana, kucuk, deger):
            if deger is None:
                return "—"
            return (f'{ana}<div style="font-size:10px;font-weight:400;opacity:.8;">'
                    f'{kucuk}</div>')

        govde.append(
            f'<tr style="background:{zemin};">'
            f'<td style="{td}font-weight:700;color:{KT_KOYU};">{s["kod"]}</td>'
            f'<td style="{td_ad}color:#41535A;">{s["ad"]}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_tl(s.get("buyukluk"))}</td>'
            f'<td style="{num}color:{_html_renk(aum_d)};font-weight:700;">'
            f'{alt(_fmt_tl(aum_d, True), _fmt_pct(aum_p), aum_d)}</td>'
            f'<td style="{num}">{fiyat_s}</td>'
            f'<td style="{num}color:{_html_renk(fi_p)};font-weight:700;">'
            f'{_fmt_pct(fi_p)}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_adet(s.get("yatirimci"))}</td>'
            f'<td style="{num}color:{_html_renk(yat_d)};font-weight:700;">'
            f'{alt(_fmt_adet(yat_d, True), _fmt_pct(yat_p), yat_d)}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_adet(s.get("pay"))}</td>'
            f'<td style="{num}color:{_html_renk(pay_d)};font-weight:700;">'
            f'{alt(_fmt_adet(pay_d, True), _fmt_pct(pay_p), pay_d)}</td>'
            f'</tr>')

    t1 = piyasa.t1_gunu(tarih)
    not_ = (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır; AUM, "
            f"fiyat, yatırımcı sayısı ve pay adedi aynı tarihle kıyaslanır."
            if kiyas else
            "Δ için geçmiş kayıt yok. Değerler kaydedildi; sonraki raporda dolacak.")

    return f"""<div style="background:#EDF2F1;padding:24px 12px;">
<div style="max-width:1080px;margin:0 auto;background:#fff;
border:1px solid {KT_CIZGI};border-radius:10px;overflow:hidden;">

  <table cellpadding="0" cellspacing="0" width="100%"
  style="border-collapse:collapse;background:{KT_KOYU};">
    <tr>
      <td style="padding:20px 22px;vertical-align:middle;">
        <div style="font-family:{FONT};font-size:18px;font-weight:700;color:#fff;
        letter-spacing:.2px;line-height:1.25;">Tematik ve Hisse Senedi Fonları
        Takip Raporu</div>
        <div style="font-family:{FONT};font-size:11px;color:{KT_ANA};margin-top:6px;">
        Veri tarihi: {tarih or "—"}</div>
      </td>
      <td align="right" style="padding:20px 22px;vertical-align:middle;
      text-align:right;">
        <div style="font-family:{FONT};font-size:11px;font-weight:500;
        letter-spacing:.7px;color:{KT_ROZET_METIN};
        background:{KT_ROZET};border:1px solid #1A7663;border-radius:14px;
        padding:6px 15px;
        display:inline-block;white-space:nowrap;">Ürün Geliştirme Birimi</div>
      </td>
    </tr>
  </table>

  {_ust_bar(kutular)}
  {_endeks_bar(endeksler)}

  <table cellpadding="0" cellspacing="0" width="100%"
  style="border-collapse:collapse;">
    <thead><tr>{bas}</tr></thead>
    <tbody>{"".join(govde)}</tbody>
  </table>

  <div style="padding:13px 20px;font-family:{FONT};font-size:10px;
  color:{KT_GRI};line-height:1.7;">
    {not_}<br>
    Üst bardaki göstergeler ve endeksler T-1 ({t1}) kapanışıdır.<br>
    Kaynaklar: tefas.gov.tr · TCMB · Borsa İstanbul · NY FED · ECB · LBMA · FT<br>
    Yatırım tavsiyesi değildir.
  </div>
</div></div>"""


def duz_metin(tarih, satirlar, kiyas, kutular, endeksler):
    def kutu_satirlari(grup):
        for k in grup:
            fark = _kutu_delta(k)
            yield (f"   {k['ad']}: {_deger_yazisi(k)}"
                   + (f"   {fark}" if fark else "")
                   + (f"   ({k['alt']})" if k['alt'] else ""))

    sat = ["Tematik ve Hisse Senedi Fonları Takip Raporu — "
           f"Veri tarihi: {tarih or '—'}",
           "ÜRÜN GELİŞTİRME BİRİMİ", "", "PİYASA"]
    sat += kutu_satirlari(kutular)
    if endeksler:
        sat += ["", "ENDEKSLER"]
        sat += kutu_satirlari(endeksler)
    sat.append("")
    onceki_grup = None
    for s in satirlar:
        if onceki_grup is not None and s.get("grup") != onceki_grup:
            sat.append("=" * 60)
        onceki_grup = s.get("grup")
        fiyat = s.get("fiyat")
        fiyat_s = _tr(fiyat, 2) if isinstance(fiyat, (int, float)) else "—"
        aum_d, pay_d, yat_d = (s.get("aum_delta"), s.get("pay_delta"),
                               s.get("yat_delta"))
        sat.append(
            f"{s['kod']}  {s['ad']}\n"
            f"   AUM: {_fmt_tl(s.get('buyukluk'))}   "
            f"Δ: {_fmt_tl(aum_d, True) if aum_d is not None else '—'}"
            f" ({_fmt_pct(s.get('aum_delta_pct'))})\n"
            f"   Fiyat: {fiyat_s}   Δ: {_fmt_pct(s.get('fiyat_delta_pct'))}\n"
            f"   Yatırımcı: {_fmt_adet(s.get('yatirimci'))}   "
            f"Δ: {_fmt_adet(yat_d, True) if yat_d is not None else '—'}"
            f" ({_fmt_pct(s.get('yat_delta_pct'))})\n"
            f"   Pay adedi: {_fmt_adet(s.get('pay'))}   "
            f"Δ: {_fmt_adet(pay_d, True) if pay_d is not None else '—'}"
            f" ({_fmt_pct(s.get('pay_delta_pct'))})")
    sat += ["", (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır." if kiyas
                 else "Δ için geçmiş kayıt yok; sonraki raporda dolacak."),
            f"Üst bardaki göstergeler ve endeksler T-1 "
            f"({piyasa.t1_gunu(tarih)}) kapanışıdır.",
            "Kaynaklar: tefas.gov.tr · TCMB · Borsa İstanbul · NY FED · "
            "ECB · LBMA · FT",
            "Yatırım tavsiyesi değildir."]
    return "\n".join(sat)


def _adresler(ortam_degiskeni):
    """Virgülle ayrılmış adres listesi -> [adres]; boşlar elenir."""
    ham = os.environ.get(ortam_degiskeni, "").strip()
    return [a.strip() for a in ham.split(",") if a.strip()]


def mail_gonder(konu, html, metin):
    kullanici = os.environ.get("SMTP_KULLANICI", "").strip()
    sifre = os.environ.get("SMTP_SIFRE", "").strip()
    alicilar = _adresler("MAIL_ALICI")
    if not (kullanici and sifre and alicilar):
        print(f"{KIRMIZI}[HATA] Mail için SMTP_KULLANICI, SMTP_SIFRE ve "
              f"MAIL_ALICI ortam değişkenleri gerekli.{RESET}")
        return False

    # Aynı adres hem To hem Cc'deyse mail iki kez gider; Cc'den eliyoruz.
    to_kume = {a.lower() for a in alicilar}
    bilgi = [a for a in _adresler("MAIL_CC") if a.lower() not in to_kume]

    sunucu = os.environ.get("SMTP_SUNUCU", "smtp.gmail.com").strip()
    port = int(os.environ.get("SMTP_PORT", "465"))

    msg = EmailMessage()
    msg["Subject"] = konu
    msg["From"] = kullanici
    msg["To"] = ", ".join(alicilar)
    # send_message() gönderilecek adresleri To/Cc başlıklarından kendisi
    # çıkarıyor; Cc'yi ayrıca smtp çağrısına vermek gerekmiyor.
    if bilgi:
        msg["Cc"] = ", ".join(bilgi)
    msg.set_content(metin)
    msg.add_alternative(html, subtype="html")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(sunucu, port, timeout=30) as smtp:
                smtp.login(kullanici, sifre)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(sunucu, port, timeout=30) as smtp:
                smtp.starttls()
                smtp.login(kullanici, sifre)
                smtp.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"{KIRMIZI}[HATA] Mail gönderilemedi: {e}{RESET}")
        return False

    print(f"{YESIL}Mail gönderildi -> {', '.join(alicilar)}"
          + (f"   (bilgi: {', '.join(bilgi)})" if bilgi else "")
          + f"{RESET}")
    return True


# ----------------------------- giriş -----------------------------

def main():
    mail_iste = "--mail" in sys.argv
    print("Veriler çekiliyor (TEFAS + piyasa + endeksler)...\n")

    tarih, satirlar, kiyas = rapor_hazirla()
    kutular, endeksler = piyasa.topla(tarih), piyasa.endeksler(tarih)
    endeks_t1_kilitle(endeksler, piyasa.t1_gunu(tarih).isoformat())
    piyasa_delta(kutular + endeksler)      # ikisi de aynı yerel geçmişe yazar
    terminal_yaz(tarih, satirlar, kiyas, kutular, endeksler)

    if not any(s.get("buyukluk") is not None for s in satirlar):
        print(f"\n{KIRMIZI}Hiçbir fon için veri alınamadı.{RESET}")
        return 1
    eksik = [s["kod"] for s in satirlar if s.get("buyukluk") is None]
    if eksik:
        # Actions'ta ::warning:: olarak görünür; mail yine de gider.
        print(f"::warning::TEFAS verisi alınamayan fonlar: {', '.join(eksik)}")
    if not mail_iste:
        return 0

    konu = f"Kuveyt Türk Portföy · Fon Raporu — {tarih}" if tarih else "Fon Raporu"
    ok = mail_gonder(konu,
                     html_olustur(tarih, satirlar, kiyas, kutular, endeksler),
                     duz_metin(tarih, satirlar, kiyas, kutular, endeksler))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
