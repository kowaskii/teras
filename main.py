#!/usr/bin/env python3
"""
TEFAS Günlük Fon Raporu
-----------------------
Belirtilen fonların GÜNLÜK GETİRİsini, FON BÜYÜKLÜĞÜnü ve büyüklükteki
GÜNLÜK DEĞİŞİMİ terminale basar; istenirse mail olarak gönderir.

Veri  -> /api/funds/fonBilgiGetir        (fiyat, günlük getiri, büyüklük)
Tarih -> /api/funds/fonFiyatBilgiGetir   (son veri tarihi)

NOT: TEFAS API'si GEÇMİŞ fon büyüklüğü vermiyor (sadece güncel değeri
döndürür, tarih parametrelerini yok sayar). Bu yüzden değişimi
hesaplayabilmek için her çalışmada büyüklükler GECMIS_DOSYA'ya kaydedilir
ve bir sonraki çalışmada bu kayıtla karşılaştırılır. İlk çalışmada
karşılaştıracak veri olmadığı için değişim sütunu boş görünür.

Mail göndermek için:  python3 main.py --mail
Gereken ortam değişkenleri (GitHub Actions'ta secret olarak tanımlanır):
    SMTP_KULLANICI   gönderen adres (ör. seninhesabin@gmail.com)
    SMTP_SIFRE       Gmail "uygulama şifresi" (16 hane, normal şifre DEĞİL)
    MAIL_ALICI       alıcı adres(ler), virgülle ayrılabilir
    SMTP_SUNUCU      opsiyonel, varsayılan smtp.gmail.com
    SMTP_PORT        opsiyonel, varsayılan 465 (SSL). 587 ise STARTTLS.
    MAIL_HER_ZAMAN   opsiyonel, "1" ise yeni veri olmasa da mail atar
"""

import json
import os
import smtplib
import sys
from email.message import EmailMessage

import requests

# ============================ AYARLAR ============================
# Kuveyt Türk Portföy Yönetimi fonları:
FONLAR = ["KPC", "KU3", "KTJ", "KNJ", "KIK", "KSR"]

# Geçmiş büyüklüklerin saklandığı dosya (script ile aynı klasörde)
GECMIS_DOSYA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "fon_gecmis.json")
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
YESIL, KIRMIZI, SOLUK, RESET = "\033[32m", "\033[31m", "\033[90m", "\033[0m"
# HTML renkler (mail)
H_YESIL, H_KIRMIZI, H_SOLUK = "#1a7f37", "#cf222e", "#6e7781"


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
    """Fiyat, günlük getiri ve fon büyüklüğünü tek çağrıda çeker."""
    rows = _post("/api/funds/fonBilgiGetir", {"fonKodu": kod.upper(), "dil": "TR"})
    if not rows:
        return None
    r = rows[0]
    return {
        "ad": r.get("fonUnvan") or kod,
        "fiyat": _sayi(r.get("sonFiyat")),
        "getiri": _sayi(r.get("gunlukGetiri")),
        "buyukluk": _sayi(r.get("portBuyukluk")),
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
    """-> {FONKODU: {"YYYY-MM-DD": buyukluk}}"""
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
    """Kayıt biçimi: {"aum":..,"fiyat":..}. Eski dosyalarda düz sayı (=aum)."""
    if isinstance(v, dict):
        return _sayi(v.get("aum")), _sayi(v.get("fiyat"))
    return _sayi(v), None


def onceki_kayit(gecmis, kod, tarih):
    """Verilen tarihten ÖNCEKİ en yakın kaydı döndürür -> (tarih, aum, fiyat)"""
    kayitlar = gecmis.get(kod.upper(), {})
    onceki = [t for t in kayitlar if t < tarih]
    if not onceki:
        return None, None, None
    t = max(onceki)
    aum, fiyat = _kayit_oku(kayitlar[t])
    return t, aum, fiyat


# --------------------------- biçimleme ---------------------------

def _fmt_tl(x, isaretli=False):
    if x is None:
        return "—"
    s = f"{x:+,.0f}" if isaretli else f"{x:,.0f}"
    return s.replace(",", ".") + " ₺"


def _fmt_pct(x):
    return "—" if x is None else f"{x:+.2f}%"


def _renk(x):
    if x is None:
        return SOLUK
    return YESIL if x >= 0 else KIRMIZI


def _html_renk(x):
    if x is None:
        return H_SOLUK
    return H_YESIL if x >= 0 else H_KIRMIZI


def _hucre(ham, deger, genislik):
    """Renk kodları görünür genişliği bozduğu için hizalamayı elle yapar."""
    pad = " " * max(0, genislik - len(ham))
    return f"{pad}{_renk(deger)}{ham}{RESET}"


# ----------------------------- toplama -----------------------------

def rapor_hazirla():
    """Verileri çeker, geçmişle karşılaştırır, geçmişi günceller.

    -> (tarih, satirlar, kiyas_tarihi, yeni_veri)
    """
    gecmis = gecmis_yukle()
    tarih = ""
    satirlar = []

    for kod in FONLAR:
        try:
            g = fon_bilgi(kod)
        except requests.RequestException as e:
            print(f"{KIRMIZI}[HATA] {kod}: {e}{RESET}")
            g = None
        if not g:
            satirlar.append({"kod": kod, "ad": "veri yok"})
            continue
        if not tarih:
            tarih = veri_tarihi(kod)
        satirlar.append({"kod": kod, "ad": g["ad"], "fiyat": g["fiyat"],
                         "getiri": g["getiri"], "buyukluk": g["buyukluk"]})

    dolu = [s for s in satirlar if s.get("buyukluk") is not None]

    # bu veri tarihi daha önce kaydedilmiş mi? (hafta sonu / tatil tekrarı)
    yeni_veri = bool(dolu) and bool(tarih) and any(
        tarih not in gecmis.get(s["kod"].upper(), {}) for s in dolu)

    onceki_tarihler = set()
    for s in dolu:
        ot, o_aum, o_fiyat = onceki_kayit(gecmis, s["kod"], tarih or "9999-99-99")
        s["onceki"] = o_aum
        s["onceki_tarih"] = ot
        if ot:
            onceki_tarihler.add(ot)
        if o_aum:
            s["fark"] = s["buyukluk"] - o_aum
            s["fark_pct"] = (s["buyukluk"] / o_aum - 1) * 100
        # fiyat farkı da AYNI kıyas tarihine göre; satır içi tutarlı olsun
        if o_fiyat and s.get("fiyat"):
            s["fiyat_fark"] = s["fiyat"] - o_fiyat
            s["fiyat_fark_pct"] = (s["fiyat"] / o_fiyat - 1) * 100

    if tarih and dolu:
        for s in dolu:
            gecmis.setdefault(s["kod"].upper(), {})[tarih] = {
                "aum": s["buyukluk"], "fiyat": s.get("fiyat")}
        gecmis_kaydet(gecmis)

    kiyas = min(onceki_tarihler) if onceki_tarihler else None
    return tarih, satirlar, kiyas, yeni_veri


# ---------------------------- terminal ----------------------------

def terminal_yaz(tarih, satirlar, kiyas):
    W = (5, 34, 18, 17, 10, 9)   # Kod, Fon Adı, AUM, AUM Δ, Fiyat, Fiyat Δ
    cizgi = "  " + "-" * (sum(W) + len(W) - 1)

    baslik = "  TEFAS Günlük Fon Raporu"
    if tarih:
        baslik += f"   (Veri tarihi: {tarih})"
    print(baslik)
    print(cizgi)
    print(f"  {'Kod':<{W[0]}} {'Fon Adı':<{W[1]}} {'AUM':>{W[2]}} "
          f"{'AUM Δ':>{W[3]}} {'Fiyat':>{W[4]}} {'Fiyat Δ':>{W[5]}}")
    print(cizgi)

    for s in satirlar:
        ad = s["ad"]
        ad_kisa = (ad[:W[1] - 2] + "..") if len(ad) > W[1] else ad
        fiyat = s.get("fiyat")
        fiyat_s = f"{fiyat:.4f}" if isinstance(fiyat, (int, float)) else "—"
        fark, fpct = s.get("fark"), s.get("fiyat_fark_pct")
        print(f"  {s['kod']:<{W[0]}} {ad_kisa:<{W[1]}} "
              f"{_fmt_tl(s.get('buyukluk')):>{W[2]}} "
              f"{_hucre(_fmt_tl(fark, isaretli=True) if fark is not None else '—', fark, W[3])} "
              f"{fiyat_s:>{W[4]}} "
              f"{_hucre(_fmt_pct(fpct), fpct, W[5])}")

    print(cizgi)
    if kiyas:
        print(f"  {SOLUK}Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır.{RESET}")
    else:
        print(f"  {SOLUK}Δ için geçmiş kayıt yok. Bugünkü değerler kaydedildi; "
              f"sonraki çalışmada fark görünecek.{RESET}")
    print(f"  {SOLUK}Kaynak: tefas.gov.tr · Yatırım tavsiyesi değildir.{RESET}")


# ------------------------------ mail ------------------------------

def html_olustur(tarih, satirlar, kiyas):
    td = ("padding:8px 10px;border-bottom:1px solid #d8dee4;"
          "font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;font-size:14px;")
    th = ("padding:8px 10px;border-bottom:2px solid #656c76;text-align:right;"
          "font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;"
          "font-size:12px;color:#424a53;text-transform:uppercase;"
          "letter-spacing:.4px;white-space:nowrap;")
    sag = td + "text-align:right;white-space:nowrap;"
    num = sag + "font-variant-numeric:tabular-nums;"

    sut = ["Kod", "Fon Adı", "AUM", "AUM Δ", "Fiyat", "Fiyat Δ"]
    bas = "".join(
        f'<th style="{th}{"text-align:left;" if i < 2 else ""}">{s}</th>'
        for i, s in enumerate(sut))

    satir_html = []
    for s in satirlar:
        fiyat = s.get("fiyat")
        fiyat_s = f"{fiyat:.4f}" if isinstance(fiyat, (int, float)) else "—"
        fark, fark_pct = s.get("fark"), s.get("fark_pct")
        fiyat_fark_pct = s.get("fiyat_fark_pct")
        # AUM Δ hücresinde tutar büyük, yüzde altında küçük
        aum_delta = (f'{_fmt_tl(fark, isaretli=True)}'
                     f'<div style="font-size:11px;font-weight:400;opacity:.75;">'
                     f'{_fmt_pct(fark_pct)}</div>') if fark is not None else "—"
        satir_html.append(
            f'<tr>'
            f'<td style="{td}font-weight:600;">{s["kod"]}</td>'
            f'<td style="{td}color:#424a53;">{s["ad"]}</td>'
            f'<td style="{num}font-weight:600;">{_fmt_tl(s.get("buyukluk"))}</td>'
            f'<td style="{num}color:{_html_renk(fark)};font-weight:600;">'
            f'{aum_delta}</td>'
            f'<td style="{num}">{fiyat_s}</td>'
            f'<td style="{num}color:{_html_renk(fiyat_fark_pct)};font-weight:600;">'
            f'{_fmt_pct(fiyat_fark_pct)}</td>'
            f'</tr>')

    if kiyas:
        not_ = (f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır "
                f"(AUM ve fiyat aynı tarihle kıyaslanır).")
    else:
        not_ = ("Δ için geçmiş kayıt yok. Değerler kaydedildi; "
                "sonraki raporda fark görünecek.")

    return f"""<div style="background:#f6f8fa;padding:24px;">
<div style="max-width:900px;margin:0 auto;background:#fff;border:1px solid #d8dee4;
border-radius:8px;overflow:hidden;">
<div style="padding:18px 20px;border-bottom:1px solid #d8dee4;">
<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;
font-size:18px;font-weight:700;color:#1f2328;">TEFAS Günlük Fon Raporu</div>
<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;
font-size:13px;color:#656c76;margin-top:4px;">Veri tarihi: {tarih or "—"}</div>
</div>
<table cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;">
<thead><tr>{bas}</tr></thead>
<tbody>{"".join(satir_html)}</tbody>
</table>
<div style="padding:14px 20px;font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;
font-size:12px;color:#656c76;line-height:1.6;">
{not_}<br>Kaynak: tefas.gov.tr · Yatırım tavsiyesi değildir.
</div>
</div></div>"""


def duz_metin(tarih, satirlar, kiyas):
    """HTML göstermeyen mail istemcileri için sade sürüm."""
    sat = [f"TEFAS Günlük Fon Raporu — Veri tarihi: {tarih or '—'}", ""]
    for s in satirlar:
        fiyat = s.get("fiyat")
        fiyat_s = f"{fiyat:.4f}" if isinstance(fiyat, (int, float)) else "—"
        fark = s.get("fark")
        sat.append(
            f"{s['kod']}  {s['ad']}\n"
            f"   AUM: {_fmt_tl(s.get('buyukluk'))}   "
            f"AUM Δ: {_fmt_tl(fark, isaretli=True) if fark is not None else '—'}"
            f" ({_fmt_pct(s.get('fark_pct'))})\n"
            f"   Fiyat: {fiyat_s}   Fiyat Δ: {_fmt_pct(s.get('fiyat_fark_pct'))}")
    sat.append("")
    sat.append(f"Δ sütunları {kiyas} tarihli kayda göre hesaplanmıştır." if kiyas
               else "Δ için geçmiş kayıt yok; sonraki raporda görünecek.")
    sat.append("Kaynak: tefas.gov.tr · Yatırım tavsiyesi değildir.")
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
    print("Veriler tefas.gov.tr'den çekiliyor...\n")

    tarih, satirlar, kiyas, yeni_veri = rapor_hazirla()
    terminal_yaz(tarih, satirlar, kiyas)

    if not any(s.get("buyukluk") is not None for s in satirlar):
        print(f"\n{KIRMIZI}Hiçbir fon için veri alınamadı.{RESET}")
        return 1

    if not mail_iste:
        return 0

    if not yeni_veri and os.environ.get("MAIL_HER_ZAMAN", "") != "1":
        # TEFAS hafta sonu/tatilde yeni veri yayınlamaz; aynı raporu
        # tekrar tekrar mailleme.
        print(f"\n{SOLUK}{tarih} verisi zaten raporlanmış, mail atlanıyor. "
              f"(MAIL_HER_ZAMAN=1 ile zorlayabilirsin){RESET}")
        return 0

    konu = f"TEFAS Fon Raporu — {tarih}" if tarih else "TEFAS Fon Raporu"
    ok = mail_gonder(konu,
                     html_olustur(tarih, satirlar, kiyas),
                     duz_metin(tarih, satirlar, kiyas))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
