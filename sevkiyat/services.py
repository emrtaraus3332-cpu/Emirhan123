"""
Araç yükleme iş kuralları.

Akış: Yükleme fişi (taslak) → Yüklendi (onay: ürünler çıkış deposundan stoktan düşer)
İptal: taslak doğrudan iptal edilir; yüklenmiş fiş için ürünler ters hareketle depoya geri girer.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from stok import services as stok
from stok.models import StokHareketi

from .models import Yukleme, YuklemeSatiri

Durum = Yukleme.Durum
Tip = StokHareketi.Tip


def satir_hazirla(satir: YuklemeSatiri):
    if not satir.birim_id:
        satir.birim = satir.malzeme.birim
    satir.ana_miktar = stok.ana_birime_cevir(satir.malzeme, satir.miktar, satir.birim)


def _hareket_tarihi(tarih):
    if tarih == timezone.localdate():
        return timezone.now()
    return timezone.make_aware(datetime.combine(tarih, time(12, 0)))


def _fefo_dagit(malzeme, depo, miktar):
    """[(parti, miktar)] — SKT'si en yakın partiden başlayarak miktarı karşılar."""
    kalan = miktar
    dagilim = []
    for bakiye in stok.fefo_partiler(malzeme, depo):
        if bakiye.parti is None:
            continue
        al = min(kalan, bakiye.miktar)
        dagilim.append((bakiye.parti, al))
        kalan -= al
        if kalan <= 0:
            break
    if kalan > 0:
        mevcut = miktar - kalan
        raise ValidationError(
            f"Yetersiz stok: {malzeme.kod} {malzeme.ad} için {depo} deposunda "
            f"{stok.sade_miktar(mevcut)} {malzeme.birim} var, {stok.sade_miktar(miktar)} gerekli."
        )
    return dagilim


@transaction.atomic
def yukleme_onayla(yukleme: Yukleme, kullanici) -> Yukleme:
    yukleme = Yukleme.objects.select_for_update().get(pk=yukleme.pk)
    if yukleme.durum != Durum.TASLAK:
        raise ValidationError("Yalnızca taslak yüklemeler onaylanabilir.")
    satirlar = list(yukleme.satirlar.select_related("malzeme", "malzeme__birim", "parti"))
    if not satirlar:
        raise ValidationError("Yüklemede ürün satırı yok.")
    tarih = _hareket_tarihi(yukleme.tarih)
    ortak = dict(
        tip=Tip.CIKIS,
        kaynak_depo=yukleme.kaynak_depo,
        tarih=tarih,
        belge_no=yukleme.irsaliye_no or yukleme.yukleme_no,
        aciklama=f"Araç yükleme {yukleme.yukleme_no} / {yukleme.arac}"
        + (f" / {yukleme.musteri}" if yukleme.musteri else ""),
        kullanici=kullanici,
    )
    for satir in satirlar:
        m = satir.malzeme
        if m.parti_takibi and satir.parti is None:
            dagilim = _fefo_dagit(m, yukleme.kaynak_depo, satir.ana_miktar)
        else:
            dagilim = [(satir.parti if m.parti_takibi else None, satir.ana_miktar)]
        for parti, miktar in dagilim:
            h = stok.hareket_kaydet(malzeme=m, parti=parti, miktar=miktar, **ortak)
            satir.hareketler.add(h)
    yukleme.durum = Durum.YUKLENDI
    yukleme.onaylayan = kullanici
    yukleme.yukleme_zamani = timezone.now()
    yukleme.save(update_fields=["durum", "onaylayan", "yukleme_zamani"])
    return yukleme


@transaction.atomic
def yukleme_iptal(yukleme: Yukleme, kullanici, neden="") -> Yukleme:
    yukleme = Yukleme.objects.select_for_update().get(pk=yukleme.pk)
    if yukleme.durum == Durum.IPTAL:
        raise ValidationError("Yükleme zaten iptal edilmiş.")
    if yukleme.durum == Durum.YUKLENDI:
        for satir in yukleme.satirlar.prefetch_related("hareketler"):
            for h in satir.hareketler.filter(tip=Tip.CIKIS):
                ters = stok.hareket_kaydet(
                    tip=Tip.GIRIS, malzeme=h.malzeme, parti=h.parti, hedef_depo=h.kaynak_depo,
                    miktar=h.miktar, belge_no=h.belge_no,
                    aciklama=f"Yükleme iptali {yukleme.yukleme_no}" + (f": {neden}" if neden else ""),
                    kullanici=kullanici,
                )
                satir.hareketler.add(ters)
    yukleme.durum = Durum.IPTAL
    if neden:
        yukleme.aciklama = (f"{yukleme.aciklama} | İptal: {neden}" if yukleme.aciklama else f"İptal: {neden}")[:255]
    yukleme.save(update_fields=["durum", "aciklama"])
    return yukleme


# --- Raporlar ---------------------------------------------------------------


@dataclass
class UrunToplami:
    kod: str
    ad: str
    birim: str
    miktar: Decimal
    palet: int
    arac_sayisi: int


def urun_toplamlari(satirlar_qs):
    """Yükleme satırlarından ürün bazında toplam (ana birim)."""
    sonuc = (
        satirlar_qs.values("malzeme__kod", "malzeme__ad", "malzeme__birim__kod")
        .annotate(
            miktar=Sum("ana_miktar"),
            palet=Sum("palet_sayisi"),
            arac_sayisi=Count("yukleme__arac", distinct=True),
        )
        .order_by("malzeme__kod")
    )
    return [
        UrunToplami(
            r["malzeme__kod"], r["malzeme__ad"], r["malzeme__birim__kod"],
            r["miktar"] or Decimal("0"), r["palet"] or 0, r["arac_sayisi"],
        )
        for r in sonuc
    ]


def birim_toplamlari(urunler):
    t = defaultdict(Decimal)
    for u in urunler:
        t[u.birim] += u.miktar
    return sorted(t.items())


def yuklenen_satirlar(baslangic, bitis=None):
    return YuklemeSatiri.objects.filter(
        yukleme__durum=Durum.YUKLENDI,
        yukleme__tarih__gte=baslangic,
        yukleme__tarih__lte=bitis or baslangic,
    )


@dataclass
class AracOzeti:
    arac: object
    yuklemeler: list = field(default_factory=list)

    @property
    def toplam_palet(self):
        return sum(y.toplam_palet for y in self.yuklemeler)

    @property
    def doluluk(self):
        if not self.arac.kapasite_palet or not self.toplam_palet:
            return None
        return round(self.toplam_palet * 100 / self.arac.kapasite_palet)


def gunluk_rapor(tarih, sadece_yuklenen=True):
    durumlar = [Durum.YUKLENDI] if sadece_yuklenen else [Durum.YUKLENDI, Durum.TASLAK]
    yuklemeler = (
        Yukleme.objects.filter(tarih=tarih, durum__in=durumlar)
        .select_related("arac", "kaynak_depo")
        .prefetch_related(
            "satirlar__malzeme", "satirlar__birim", "satirlar__parti",
            "satirlar__hareketler__parti",
        )
        .order_by("arac__plaka", "id")
    )
    araclar = {}
    for y in yuklemeler:
        araclar.setdefault(y.arac_id, AracOzeti(y.arac)).yuklemeler.append(y)
    urunler = urun_toplamlari(yuklenen_satirlar(tarih))
    return {
        "araclar": list(araclar.values()),
        "urunler": urunler,
        "birim_toplamlari": birim_toplamlari(urunler),
        "yukleme_sayisi": sum(1 for y in yuklemeler if y.durum == Durum.YUKLENDI),
        "taslak_sayisi": sum(1 for y in yuklemeler if y.durum == Durum.TASLAK),
        "arac_sayisi": len({y.arac_id for y in yuklemeler if y.durum == Durum.YUKLENDI}),
        "toplam_palet": sum(u.palet for u in urunler),
    }


def donem_ozeti(baslangic, bitis):
    satirlar = yuklenen_satirlar(baslangic, bitis)
    gunluk = defaultdict(lambda: {"yukleme": set(), "arac": set(), "palet": 0, "birimler": defaultdict(Decimal)})
    for s in satirlar.values(
        "yukleme_id", "yukleme__tarih", "yukleme__arac_id", "palet_sayisi",
        "ana_miktar", "malzeme__birim__kod",
    ):
        g = gunluk[s["yukleme__tarih"]]
        g["yukleme"].add(s["yukleme_id"])
        g["arac"].add(s["yukleme__arac_id"])
        g["palet"] += s["palet_sayisi"] or 0
        g["birimler"][s["malzeme__birim__kod"]] += s["ana_miktar"]
    gunler = [
        {
            "tarih": t,
            "yukleme_sayisi": len(g["yukleme"]),
            "arac_sayisi": len(g["arac"]),
            "palet": g["palet"],
            "birimler": sorted(g["birimler"].items()),
        }
        for t, g in sorted(gunluk.items())
    ]
    urunler = urun_toplamlari(satirlar)
    return {"gunler": gunler, "urunler": urunler, "birim_toplamlari": birim_toplamlari(urunler)}
