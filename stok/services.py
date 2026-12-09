"""
Stok iş kuralları. Stok bakiyesi YALNIZCA bu modül üzerinden değişir;
böylece her bakiye değişikliğinin bir hareket kaydı olur (izlenebilirlik).
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from .models import Depo, Malzeme, MalzemeBirimi, Parti, StokBakiye, StokHareketi

Tip = StokHareketi.Tip


MIKTAR_HASSASIYET = Decimal("0.001")


def sade_miktar(miktar: Decimal) -> Decimal:
    """Gereksiz ondalık sıfırları atar (300.000 -> 300, 12.500 -> 12.5); bilimsel gösterime düşmez."""
    if miktar == miktar.to_integral_value():
        return miktar.quantize(Decimal("1"))
    return miktar.normalize()


def kullanilabilir_birimler(malzeme):
    """[(birim, katsayi)] — ana birim katsayı 1 ile ilk sırada."""
    sonuc = [(malzeme.birim, Decimal("1"))]
    for mb in malzeme.birimler.select_related("birim").order_by("katsayi"):
        sonuc.append((mb.birim, mb.katsayi))
    return sonuc


def ana_birime_cevir(malzeme, miktar, birim=None) -> Decimal:
    """Verilen birimdeki miktarı malzemenin ana (stok) birimine çevirir."""
    miktar = Decimal(miktar)
    if birim is None or birim.pk == malzeme.birim_id:
        return miktar
    mb = MalzemeBirimi.objects.filter(malzeme=malzeme, birim=birim).first()
    if mb is None:
        raise ValidationError(f"{malzeme.kod} için {birim} birimi tanımlı değil.")
    return (miktar * mb.katsayi).quantize(MIKTAR_HASSASIYET)


def _bakiye_kilitle(malzeme, parti, depo):
    """Bakiye satırını kilitleyerek getirir; yoksa oluşturur."""
    bakiye = (
        StokBakiye.objects.select_for_update()
        .filter(malzeme=malzeme, parti=parti, depo=depo)
        .first()
    )
    if bakiye is None:
        bakiye = StokBakiye.objects.create(malzeme=malzeme, parti=parti, depo=depo)
        bakiye = StokBakiye.objects.select_for_update().get(pk=bakiye.pk)
    return bakiye


def mevcut_miktar(malzeme, depo, parti=None):
    bakiye = StokBakiye.objects.filter(malzeme=malzeme, depo=depo, parti=parti).first()
    return bakiye.miktar if bakiye else Decimal("0")


@transaction.atomic
def hareket_kaydet(
    *,
    tip,
    malzeme: Malzeme,
    miktar,
    kaynak_depo: Depo | None = None,
    hedef_depo: Depo | None = None,
    parti: Parti | None = None,
    tarih=None,
    belge_no="",
    aciklama="",
    kullanici=None,
) -> StokHareketi:
    miktar = Decimal(miktar)
    if miktar <= 0:
        raise ValidationError("Miktar sıfırdan büyük olmalıdır.")
    if not malzeme.aktif:
        raise ValidationError(f"{malzeme} pasif durumda; hareket yapılamaz.")
    if malzeme.parti_takibi and parti is None:
        raise ValidationError(f"{malzeme} parti takipli; parti seçilmelidir.")
    if not malzeme.parti_takibi:
        parti = None
    if parti is not None and parti.malzeme_id != malzeme.pk:
        raise ValidationError("Seçilen parti bu malzemeye ait değil.")

    if tip in StokHareketi.KAYNAK_GEREKLI and kaynak_depo is None:
        raise ValidationError("Bu hareket tipi için kaynak depo zorunludur.")
    if tip in StokHareketi.HEDEF_GEREKLI and hedef_depo is None:
        raise ValidationError("Bu hareket tipi için hedef depo zorunludur.")
    if tip not in StokHareketi.KAYNAK_GEREKLI:
        kaynak_depo = None
    if tip not in StokHareketi.HEDEF_GEREKLI:
        hedef_depo = None
    if kaynak_depo and hedef_depo and kaynak_depo.pk == hedef_depo.pk:
        raise ValidationError("Kaynak ve hedef depo aynı olamaz.")
    for depo in (kaynak_depo, hedef_depo):
        if depo is not None and not depo.aktif:
            raise ValidationError(f"{depo} pasif durumda; hareket yapılamaz.")

    if kaynak_depo is not None:
        bakiye = _bakiye_kilitle(malzeme, parti, kaynak_depo)
        if bakiye.miktar < miktar:
            raise ValidationError(
                f"Yetersiz stok: {kaynak_depo} deposunda "
                f"{bakiye.miktar} {malzeme.birim} mevcut, {miktar} istendi."
            )
        StokBakiye.objects.filter(pk=bakiye.pk).update(miktar=F("miktar") - miktar)

    if hedef_depo is not None:
        bakiye = _bakiye_kilitle(malzeme, parti, hedef_depo)
        StokBakiye.objects.filter(pk=bakiye.pk).update(miktar=F("miktar") + miktar)

    return StokHareketi.objects.create(
        tip=tip,
        tarih=tarih or timezone.now(),
        malzeme=malzeme,
        parti=parti,
        kaynak_depo=kaynak_depo,
        hedef_depo=hedef_depo,
        miktar=miktar,
        belge_no=belge_no,
        aciklama=aciklama,
        kullanici=kullanici,
    )


@transaction.atomic
def sayim_kaydet(*, malzeme, depo, sayilan_miktar, parti=None, kullanici=None, aciklama=""):
    """Sayılan miktarı sistemle karşılaştırır, fark varsa düzeltme hareketi üretir."""
    sayilan_miktar = Decimal(sayilan_miktar)
    if sayilan_miktar < 0:
        raise ValidationError("Sayılan miktar negatif olamaz.")
    if not malzeme.parti_takibi:
        parti = None
    sistem = _bakiye_kilitle(malzeme, parti, depo).miktar
    fark = sayilan_miktar - sistem
    if fark == 0:
        return None
    ortak = dict(
        malzeme=malzeme,
        parti=parti,
        miktar=abs(fark),
        kullanici=kullanici,
        aciklama=aciklama or f"Sayım: sistem {sistem}, sayılan {sayilan_miktar}",
    )
    if fark > 0:
        return hareket_kaydet(tip=Tip.SAYIM_FAZLA, hedef_depo=depo, **ortak)
    return hareket_kaydet(tip=Tip.SAYIM_EKSIK, kaynak_depo=depo, **ortak)


def parti_bul_veya_olustur(*, malzeme, parti_no, uretim_tarihi=None, skt=None, tedarikci=""):
    parti_no = parti_no.strip()
    parti, olusturuldu = Parti.objects.get_or_create(
        malzeme=malzeme,
        parti_no=parti_no,
        defaults=dict(uretim_tarihi=uretim_tarihi, skt=skt, tedarikci=tedarikci),
    )
    if olusturuldu and parti.skt is None and uretim_tarihi and malzeme.raf_omru_gun:
        parti.skt = uretim_tarihi + timedelta(days=malzeme.raf_omru_gun)
        parti.save(update_fields=["skt"])
    if olusturuldu:
        parti.full_clean()
    return parti


def fefo_partiler(malzeme, depo):
    """İlk son kullanma tarihi gelen önce çıkar (FEFO) sırasıyla stoktaki partiler."""
    return (
        StokBakiye.objects.filter(malzeme=malzeme, depo=depo, miktar__gt=0)
        .select_related("parti")
        .order_by(F("parti__skt").asc(nulls_last=True), "parti__parti_no")
    )


@dataclass
class KritikStok:
    malzeme: Malzeme
    toplam: Decimal


def kritik_stoklar():
    """Toplam stoğu minimum seviyenin altında/eşit olan aktif malzemeler."""
    toplamlar = dict(
        StokBakiye.objects.values_list("malzeme").annotate(t=Sum("miktar")).values_list(
            "malzeme", "t"
        )
    )
    sonuc = []
    for m in Malzeme.objects.filter(aktif=True, min_stok__gt=0).select_related("birim"):
        toplam = toplamlar.get(m.pk) or Decimal("0")
        if toplam <= m.min_stok:
            sonuc.append(KritikStok(m, toplam))
    sonuc.sort(key=lambda k: (k.toplam / k.malzeme.min_stok))
    return sonuc


def skt_yaklasanlar(gun):
    """SKT'si `gun` gün içinde dolacak (veya dolmuş) ve stokta bulunan partiler."""
    sinir = timezone.localdate() + timedelta(days=gun)
    return (
        StokBakiye.objects.filter(miktar__gt=0, parti__skt__isnull=False, parti__skt__lte=sinir)
        .select_related("malzeme", "malzeme__birim", "parti", "depo")
        .order_by("parti__skt")
    )
