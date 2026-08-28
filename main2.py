#!/usr/bin/env python3
"""
Mail teslim testi (geçici)
--------------------------
Amaç: GitHub'ın zamanlanmış işleri hangi saatte gerçekten çalıştırdığını
ölçmek. main.py'nin rapor şablonunu aynen kullanır, ama iki farkla:

  1. "Bugünün verisi zaten raporlandı" kapısı YOK — her tetiklemede mail
     atar. Ölçtüğümüz şey teslimat, verinin yeniliği değil.
  2. fon_gecmis.json / piyasa_gecmis.json'a hiçbir şey YAZMAZ. Bu yüzden
     main.py'nin günlük akışını ve Δ hesaplarını bozmaz.

Konu satırına tetikleme saati girer; hangi cron'un düştüğü böyle anlaşılır.
Veri çekilemezse mail yine gider (şablon boş kutularla), çünkü test edilen
şey mailin düşüp düşmediği.

Alıcılar main.py ile aynı yerden gelir: MAIL_ALICI (To), MAIL_CC (Cc),
SMTP_KULLANICI, SMTP_SIFRE.

Test bitince bu dosya ve .github/workflows/mail-testi.yml silinebilir.
"""

import datetime
import sys

import main
import piyasa


def tr_saati():
    """TR saatiyle şimdi (GitHub Actions UTC çalışıyor)."""
    return (datetime.datetime.now(datetime.timezone.utc)
            + datetime.timedelta(hours=3))


def fon_satirlari(tarih, gecmis):
    """Fon satırları + kıyas tarihi. rapor_hazirla()'nın yazmayan sürümü.

    rapor_hazirla() geçmişe kayıt attığı için burada kullanılamıyor;
    aynı işi yapıp dosyaya dokunmuyoruz.
    """
    grup_no = {kod: i for i, grup in enumerate(main.FON_GRUPLARI) for kod in grup}
    satirlar, onceki_tarihler = [], set()

    for kod in main.FONLAR:
        try:
            g = main.fon_bilgi(kod)
        except Exception:                       # test koşusu veriye takılmasın
            g = None
        if not g:
            satirlar.append({"kod": kod, "ad": "veri yok", "grup": grup_no[kod]})
            continue

        s = {"kod": kod, "grup": grup_no[kod], **g}
        ot, o_aum, o_fiyat, o_yat = main.onceki_kayit(
            gecmis, kod, tarih or "9999-99-99")
        if ot:
            onceki_tarihler.add(ot)
        if o_aum and s.get("buyukluk"):
            s["aum_delta"] = s["buyukluk"] - o_aum
            s["aum_delta_pct"] = (s["buyukluk"] / o_aum - 1) * 100
        if o_fiyat and s.get("fiyat"):
            s["fiyat_delta_pct"] = (s["fiyat"] / o_fiyat - 1) * 100
        if o_yat and s.get("yatirimci") is not None:
            s["yat_delta"] = s["yatirimci"] - o_yat
            s["yat_delta_pct"] = (s["yatirimci"] / o_yat - 1) * 100
        satirlar.append(s)

    return satirlar, (min(onceki_tarihler) if onceki_tarihler else None)


def piyasa_kutulari(tarih):
    """Üst bar + endeks şeridi. piyasa_delta() yerel geçmişe yazdığı için
    kullanılmıyor; günlük değişim kaynağın verdiği önceki değerden kuruluyor.
    """
    try:
        kutular = piyasa.topla(tarih)
        endeksler = piyasa.endeksler(tarih)
        main.endeks_t1_kilitle(endeksler, piyasa.t1_gunu(tarih).isoformat())
    except Exception:
        return [], []

    for k in kutular + endeksler:
        if k.get("sayi") is not None and k.get("onceki"):
            k["delta"] = k["sayi"] - k["onceki"]
            k["delta_pct"] = (k["sayi"] / k["onceki"] - 1) * 100
    return kutular, endeksler


def main2():
    an = tr_saati()
    damga = an.strftime("%d.%m %H:%M")
    print(f"Mail teslim testi — tetikleme {damga} TR\n")

    try:
        tarih = main.veri_tarihi(main.FONLAR[0])
    except Exception:
        tarih = ""
    gecmis = main.gecmis_yukle()                # yalnız okuma

    satirlar, kiyas = fon_satirlari(tarih, gecmis)
    kutular, endeksler = piyasa_kutulari(tarih)

    print(f"Veri tarihi: {tarih or '—'} · {len(satirlar)} fon satırı · "
          f"{len(kutular)} gösterge · {len(endeksler)} endeks")

    konu = f"[TEST {damga}] Kuveyt Türk Portföy · Fon Raporu"
    ok = main.mail_gonder(
        konu,
        main.html_olustur(tarih, satirlar, kiyas, kutular, endeksler),
        main.duz_metin(tarih, satirlar, kiyas, kutular, endeksler))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main2())
