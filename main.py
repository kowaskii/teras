#!/usr/bin/env python3
"""
TEFAS Günlük Fon Raporu
-----------------------
Kuveyt Türk Portföy fonlarının AUM, fiyat ve yatırımcı sayısını; bunların
bir önceki kayda göre değişimini (Δ) ve üst barda piyasa göstergelerini
raporlar. Terminale basar, istenirse mail atar.

Fon verisi -> /api/funds/fonBilgiGetir       (fiyat, AUM, yatırımcı sayısı)
Veri tarihi -> /api/funds/fonFiyatBilgiGetir
Piyasa      -> piyasa.py (TCMB, NY FED, ECB, LBMA, EVDS 3)

NOT: TEFAS API'si GEÇMİŞ veri vermiyor (tarih parametrelerini yok sayar).
Δ sütunları bu yüzden GECMIS_DOSYA'daki yerel kayıtla karşılaştırılarak
hesaplanır; ilk çalışmada kıyas verisi olmadığı için boş görünür.

Fon verileri raporun veri tarihine (T) aittir; üst bardaki piyasa
göstergeleri ise T-1 gününün kapanış/fixing değerleridir ve kutulardaki
değişim T-1'in günlük değişimidir. Önceki değerler kaynağın kendisinden
gelir (bkz. piyasa.py); gelmezse PIYASA_GECMIS_DOSYA'daki yerel kayıt
yedek olarak kullanılır.

Mail için:  python3 main.py --mail
Ortam değişkenleri: SMTP_KULLANICI, SMTP_SIFRE, MAIL_ALICI
                    SMTP_SUNUCU (vars. smtp.gmail.com), SMTP_PORT (vars. 465)
                    MAIL_HER_ZAMAN=1 -> yeni veri olmasa da gönder
"""

import json
import os
import smtplib
import sys
from email.message import EmailMessage

import requests

import piyasa

# ============================ AYARLAR ============================
# Raporda gruplar arasına belirgin bir ayırıcı çizgi girer.
FON_GRUPLARI = [
    ["KPC", "KU3", "KTJ", "KNJ", "KIK", "KSR"],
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
KT_CIZGI = "#CDE4DE"
KT_METIN = "#16252B"
KT_GRI = "#6B7C82"
KT_ACIK_YESIL = "#1CB89B"   # başlıktaki ekip rozeti
H_ARTI, H_EKSI = "#12805C", "#C0392B"


# ------------------------------ veri ------------------------------

def _post(endpoint, payload):
    r = session.post(f"{ROOT}{endpoint}", json=payload, timeout=30)
    r.raise_for_status()
    body = r.json()
    return body.get("resultList") or body.get("data") or []


def _sayi(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def fon_bilgi(kod):
    """Fiyat, AUM ve yatırımcı sayısını tek çağrıda çeker."""
    rows = _post("/api/funds/fonBilgiGetir", {"fonKodu": kod.upper(), "dil": "TR"})
    if not rows:
        return None
    r = rows[0]
    return {
        "ad": r.get("fonUnvan") or kod,
        "fiyat": _sayi(r.get("sonFiyat")),
        "buyukluk": _sayi(r.get("portBuyukluk")),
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
    """Kayıt: {"aum","fiyat","yatirimci"}. Eski dosyalarda düz sayı (=aum)."""
    if isinstance(v, dict):
        return _sayi(v.get("aum")), _sayi(v.get("fiyat")), _sayi(v.get("yatirimci"))
    return _sayi(v), None, None


def onceki_kayit(gecmis, kod, tarih):
    """Verilen tarihten ÖNCEKİ en yakın kayıt -> (tarih, aum, fiyat, yatirimci)"""
    kayitlar = gecmis.get(kod.upper(), {})
    onceki = [t for t in kayitlar if t < tarih]
    if not onceki:
        return None, None, None, None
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
    """-> (tarih, satirlar, kiyas_tarihi, yeni_veri)"""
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

    dolu = [s for s in satirlar if s.get("buyukluk") is not None]
    yeni_veri = bool(dolu) and bool(tarih) and any(
        tarih not in gecmis.get(s["kod"].upper(), {}) for s in dolu)

    onceki_tarihler = set()
    for s in dolu:
        ot, o_aum, o_fiyat, o_yat = onceki_kayit(gecmis, s["kod"],
                                                 tarih or "9999-99-99")
        s["onceki_tarih"] = ot
        if ot:
            onceki_tarihler.add(ot)
        # üç Δ da AYNI kıyas tarihine göre; satır içi tutarlı olsun
        if o_aum:
            s["aum_delta"] = s["buyukluk"] - o_aum
            s["aum_delta_pct"] = (s["buyukluk"] / o_aum - 1) * 100
        if o_fiyat and s.get("fiyat"):
            s["fiyat_delta_pct"] = (s["fiyat"] / o_fiyat - 1) * 100
        if o_yat and s.get("yatirimci") is not None:
            s["yat_delta"] = s["yatirimci"] - o_yat
            s["yat_delta_pct"] = (s["yatirimci"] / o_yat - 1) * 100

    if tarih and dolu:
        for s in dolu:
            gecmis.setdefault(s["kod"].upper(), {})[tarih] = {
                "aum": s["buyukluk"], "fiyat": s.get("fiyat"),
                "yatirimci": s.get("yatirimci")}
        gecmis_kaydet(gecmis)

    return tarih, satirlar, (min(onceki_tarihler) if onceki_tarihler else None), yeni_veri


# ---------------------------- terminal ----------------------------

def terminal_yaz(tarih, satirlar, kiyas, kutular):
    W = (5, 28, 18, 16, 9, 9, 10, 10)
    cizgi = "  " + "-" * (sum(W) + len(W) - 1)

    baslik = f"  {KALIN}TEFAS Günlük Fon Raporu{RESET}"
    if tarih:
        baslik += f"   {SOLUK}(Veri tarihi: {tarih}){RESET}"
    print(baslik)

    # üst bar: piyasa göstergeleri, satır başına dört kutu
    print(cizgi)
    for i in range(0, len(kutular), 4):
        grup = kutular[i:i + 4]
        print("  " + "".join(f"{k['ad']:<26}" for k in grup).rstrip())
        print("  " + "".join(f"{KALIN}{k['deger']}{RESET}"
                             + " " * max(0, 26 - len(k['deger'])) for k in grup).rstrip())
        # günlük değişim
        satir = ""
        for k in grup:
            ham = _kutu_delta(k) or "—"
            satir += f"{_renk(k.get('delta'))}{ham}{RESET}" + " " * max(0, 26 - len(ham))
        print("  " + satir.rstrip())
    print(cizgi)

    print(f"  {'Kod':<{W[0]}} {'Fon Adı':<{W[1]}} {'AUM':>{W[2]}} {'AUM Δ':>{W[3]}} "
          f"{'Fiyat':>{W[4]}} {'Fiyat Δ':>{W[5]}} {'Yatırımcı':>{W[6]}} "
          f"{'Yatırımcı Δ':>{W[7]}}")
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
        fiyat_s = _tr(fiyat, 4) if isinstance(fiyat, (int, float)) else "—"
        ad_d, fi_d, ya_d = (s.get("aum_delta"), s.get("fiyat_delta_pct"),
                            s.get("yat_delta"))
        print(f"  {s['kod']:<{W[0]}} {ad_kisa:<{W[1]}} "
              f"{_fmt_tl(s.get('buyukluk')):>{W[2]}} "
              f"{_hucre(_fmt_tl(ad_d, True) if ad_d is not None else '—', ad_d, W[3])} "
              f"{fiyat_s:>{W[4]}} "
              f"{_hucre(_fmt_pct(fi_d), fi_d, W[5])} "
              f"{_fmt_adet(s.get('yatirimci')):>{W[6]}} "
              f"{_hucre(_fmt_adet(ya_d, True) if ya_d is not None else '—', ya_d, W[7])}")

    print(cizgi)
    print(f"  {SOLUK}" + (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır."
                          if kiyas else
                          "Δ için geçmiş kayıt yok; sonraki çalışmada dolacak.")
          + f"{RESET}")
    print(f"  {SOLUK}Üst bar T-1 ({piyasa.t1_gunu(tarih)}) kapanışıdır · "
          f"Kaynak: tefas.gov.tr, TCMB, NY FED, ECB, LBMA · "
          f"Yatırım tavsiyesi değildir.{RESET}")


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
        hucreler.append(
            f'<td width="25%" style="padding:9px 14px 10px;vertical-align:top;'
            f'border-right:1px solid {KT_CIZGI};border-bottom:1px solid {KT_CIZGI};">'
            f'<div style="font-family:{FONT};font-size:9px;letter-spacing:.6px;'
            f'text-transform:uppercase;color:{KT_GRI};">{k["ad"]}</div>'
            f'<div style="font-family:{FONT};font-size:15px;font-weight:700;'
            f'color:{KT_KOYU};margin-top:2px;white-space:nowrap;">{k["deger"]}</div>'
            f'{fark_html}{alt_html}</td>')
    satirlar = []
    for i in range(0, len(hucreler), 4):
        satirlar.append("<tr>" + "".join(hucreler[i:i + 4]) + "</tr>")
    return (f'<table cellpadding="0" cellspacing="0" width="100%" '
            f'style="border-collapse:collapse;background:{KT_ACIK};">'
            f'{"".join(satirlar)}</table>')


def html_olustur(tarih, satirlar, kiyas, kutular):
    th = (f"padding:9px 12px;text-align:right;font-family:{FONT};font-size:10px;"
          f"color:#EAF6F2;text-transform:uppercase;letter-spacing:.5px;"
          f"white-space:nowrap;background:{KT_KOYU};")
    td = (f"padding:9px 12px;border-bottom:1px solid {KT_CIZGI};"
          f"font-family:{FONT};font-size:12px;color:{KT_METIN};")
    num = td + "text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;"

    sut = ["Kod", "Fon Adı", "AUM", "AUM Δ", "Fiyat", "Fiyat Δ",
           "Yatırımcı", "Yatırımcı Δ"]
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
        fiyat_s = _tr(fiyat, 4) if isinstance(fiyat, (int, float)) else "—"
        aum_d, aum_p = s.get("aum_delta"), s.get("aum_delta_pct")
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
            f'<td style="{td}color:#41535A;">{s["ad"]}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_tl(s.get("buyukluk"))}</td>'
            f'<td style="{num}color:{_html_renk(aum_d)};font-weight:700;">'
            f'{alt(_fmt_tl(aum_d, True), _fmt_pct(aum_p), aum_d)}</td>'
            f'<td style="{num}">{fiyat_s}</td>'
            f'<td style="{num}color:{_html_renk(fi_p)};font-weight:700;">'
            f'{_fmt_pct(fi_p)}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_adet(s.get("yatirimci"))}</td>'
            f'<td style="{num}color:{_html_renk(yat_d)};font-weight:700;">'
            f'{alt(_fmt_adet(yat_d, True), _fmt_pct(yat_p), yat_d)}</td>'
            f'</tr>')

    t1 = piyasa.t1_gunu(tarih)
    not_ = (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır; AUM, fiyat ve "
            f"yatırımcı sayısı aynı tarihle kıyaslanır."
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
        <div style="font-family:{FONT};font-size:12px;font-weight:700;
        letter-spacing:.4px;color:#FFFFFF;
        background:{KT_ACIK_YESIL};border-radius:4px;padding:8px 14px;
        display:inline-block;white-space:nowrap;">Ürün Geliştirme Birimi</div>
      </td>
    </tr>
  </table>

  {_ust_bar(kutular)}

  <table cellpadding="0" cellspacing="0" width="100%"
  style="border-collapse:collapse;">
    <thead><tr>{bas}</tr></thead>
    <tbody>{"".join(govde)}</tbody>
  </table>

  <div style="padding:13px 20px;font-family:{FONT};font-size:10px;
  color:{KT_GRI};line-height:1.7;">
    {not_}<br>
    Üst bardaki göstergeler T-1 ({t1}) kapanışıdır.<br>
    Kaynaklar: tefas.gov.tr · TCMB · NY FED · ECB · LBMA<br>
    Yatırım tavsiyesi değildir.
  </div>
</div></div>"""


def duz_metin(tarih, satirlar, kiyas, kutular):
    sat = ["Tematik ve Hisse Senedi Fonları Takip Raporu — "
           f"Veri tarihi: {tarih or '—'}",
           "ÜRÜN GELİŞTİRME BİRİMİ", "", "PİYASA"]
    for k in kutular:
        fark = _kutu_delta(k)
        sat.append(f"   {k['ad']}: {k['deger']}"
                   + (f"   {fark}" if fark else "")
                   + (f"   ({k['alt']})" if k['alt'] else ""))
    sat.append("")
    onceki_grup = None
    for s in satirlar:
        if onceki_grup is not None and s.get("grup") != onceki_grup:
            sat.append("=" * 60)
        onceki_grup = s.get("grup")
        fiyat = s.get("fiyat")
        fiyat_s = _tr(fiyat, 4) if isinstance(fiyat, (int, float)) else "—"
        aum_d, yat_d = s.get("aum_delta"), s.get("yat_delta")
        sat.append(
            f"{s['kod']}  {s['ad']}\n"
            f"   AUM: {_fmt_tl(s.get('buyukluk'))}   "
            f"Δ: {_fmt_tl(aum_d, True) if aum_d is not None else '—'}"
            f" ({_fmt_pct(s.get('aum_delta_pct'))})\n"
            f"   Fiyat: {fiyat_s}   Δ: {_fmt_pct(s.get('fiyat_delta_pct'))}\n"
            f"   Yatırımcı: {_fmt_adet(s.get('yatirimci'))}   "
            f"Δ: {_fmt_adet(yat_d, True) if yat_d is not None else '—'}"
            f" ({_fmt_pct(s.get('yat_delta_pct'))})")
    sat += ["", (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır." if kiyas
                 else "Δ için geçmiş kayıt yok; sonraki raporda dolacak."),
            f"Üst bardaki göstergeler T-1 ({piyasa.t1_gunu(tarih)}) kapanışıdır.",
            "Kaynaklar: tefas.gov.tr · TCMB · NY FED · ECB · LBMA",
            "Yatırım tavsiyesi değildir."]
    return "\n".join(sat)


def mail_gonder(konu, html, metin):
    kullanici = os.environ.get("SMTP_KULLANICI", "").strip()
    sifre = os.environ.get("SMTP_SIFRE", "").strip()
    alici_ham = os.environ.get("MAIL_ALICI", "").strip()
    if not (kullanici and sifre and alici_ham):
        print(f"{KIRMIZI}[HATA] Mail için SMTP_KULLANICI, SMTP_SIFRE ve "
              f"MAIL_ALICI ortam değişkenleri gerekli.{RESET}")
        return False

    alicilar = [a.strip() for a in alici_ham.split(",") if a.strip()]
    sunucu = os.environ.get("SMTP_SUNUCU", "smtp.gmail.com").strip()
    port = int(os.environ.get("SMTP_PORT", "465"))

    msg = EmailMessage()
    msg["Subject"] = konu
    msg["From"] = kullanici
    msg["To"] = ", ".join(alicilar)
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

    print(f"{YESIL}Mail gönderildi -> {', '.join(alicilar)}{RESET}")
    return True


# ----------------------------- giriş -----------------------------

def main():
    mail_iste = "--mail" in sys.argv
    print("Veriler çekiliyor (TEFAS + piyasa)...\n")

    tarih, satirlar, kiyas, yeni_veri = rapor_hazirla()
    kutular = piyasa_delta(piyasa.topla(tarih))
    terminal_yaz(tarih, satirlar, kiyas, kutular)

    if not any(s.get("buyukluk") is not None for s in satirlar):
        print(f"\n{KIRMIZI}Hiçbir fon için veri alınamadı.{RESET}")
        return 1
    if not mail_iste:
        return 0
    if not yeni_veri and os.environ.get("MAIL_HER_ZAMAN", "") != "1":
        print(f"\n{SOLUK}{tarih} verisi zaten raporlanmış, mail atlanıyor. "
              f"(MAIL_HER_ZAMAN=1 ile zorlayabilirsin){RESET}")
        return 0

    konu = f"Kuveyt Türk Portföy · Fon Raporu — {tarih}" if tarih else "Fon Raporu"
    ok = mail_gonder(konu,
                     html_olustur(tarih, satirlar, kiyas, kutular),
                     duz_metin(tarih, satirlar, kiyas, kutular))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
