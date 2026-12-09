"""
Hammadde / satın alma iş kuralları.

Akış:  Sipariş (taslak → onay)  →  Mal kabul (karantinaya giriş)
       →  Kalite kontrol (kabul: hedef depoya transfer, red: iade veya imha)

Kalite kontrolü gerekmeyen malzemeler mal kabulde doğrudan hedef depoya girer.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from stok import services as stok
from stok.models import Depo, Malzeme, StokBakiye, StokHareketi

from .models import (
    KaliteKontrol,
    MalKabul,
    MalKabulSatiri,
    SatinAlmaSiparisi,
    SiparisSatiri,
    TedarikciMalzeme,
)

Durum = SatinAlmaSiparisi.Durum
KD = MalKabulSatiri.KaliteDurumu
HTip = StokHareketi.Tip


# --- Sipariş ----------------------------------------------------------------


def siparis_satiri_hazirla(satir: SiparisSatiri):
    """Kaydetmeden önce ana birim miktarını hesaplar."""
    satir.ana_miktar = stok.ana_birime_cevir(satir.malzeme, satir.miktar, satir.birim)


@transaction.atomic
def siparis_onayla(siparis: SatinAlmaSiparisi, kullanici):
    siparis = SatinAlmaSiparisi.objects.select_for_update().get(pk=siparis.pk)
    if siparis.durum != Durum.TASLAK:
        raise ValidationError("Yalnızca taslak siparişler onaylanabilir.")
    if not siparis.satirlar.exists():
        raise ValidationError("Satırı olmayan sipariş onaylanamaz.")
    if not siparis.tedarikci.onayli:
        raise ValidationError(
            f"{siparis.tedarikci} onaylı tedarikçi listesinde değil; sipariş onaylanamaz."
        )
    if not siparis.tedarikci.aktif:
        raise ValidationError(f"{siparis.tedarikci} pasif durumda.")
    siparis.durum = Durum.ONAYLANDI
    siparis.onaylayan = kullanici
    siparis.onay_zamani = timezone.now()
    siparis.save(update_fields=["durum", "onaylayan", "onay_zamani"])
    return siparis


@transaction.atomic
def siparis_iptal(siparis: SatinAlmaSiparisi):
    siparis = SatinAlmaSiparisi.objects.select_for_update().get(pk=siparis.pk)
    if siparis.durum not in (Durum.TASLAK, Durum.ONAYLANDI):
        raise ValidationError("Teslimat başlamış veya kapanmış sipariş iptal edilemez; kapatın.")
    siparis.durum = Durum.IPTAL
    siparis.save(update_fields=["durum"])
    return siparis


@transaction.atomic
def siparis_kapat(siparis: SatinAlmaSiparisi):
    """Kalan miktar beklenmeyecekse siparişi elle tamamlar."""
    siparis = SatinAlmaSiparisi.objects.select_for_update().get(pk=siparis.pk)
    if siparis.durum not in SatinAlmaSiparisi.ACIK_DURUMLAR:
        raise ValidationError("Yalnızca açık siparişler kapatılabilir.")
    siparis.durum = Durum.TAMAMLANDI
    siparis.save(update_fields=["durum"])
    return siparis


def _siparis_durumu_guncelle(siparis: SatinAlmaSiparisi):
    satirlar = list(siparis.satirlar.all())
    if all(s.teslim_alinan >= s.ana_miktar for s in satirlar):
        siparis.durum = Durum.TAMAMLANDI
    elif any(s.teslim_alinan > 0 for s in satirlar):
        siparis.durum = Durum.KISMI
    siparis.save(update_fields=["durum"])


# --- Mal kabul --------------------------------------------------------------


@dataclass
class KabulSatiriGirdisi:
    malzeme: Malzeme
    miktar: Decimal
    birim: object = None
    hedef_depo: Depo | None = None
    siparis_satiri: SiparisSatiri | None = None
    parti_no: str = ""
    uretim_tarihi: object = None
    skt: object = None


@transaction.atomic
def mal_kabul_kaydet(*, mal_kabul: MalKabul, satirlar: list[KabulSatiriGirdisi], kullanici):
    """Başlığı ve satırları kaydeder, stok girişlerini yapar."""
    if not satirlar:
        raise ValidationError("En az bir satır girilmelidir.")
    siparis = mal_kabul.siparis
    if siparis is not None:
        siparis = SatinAlmaSiparisi.objects.select_for_update().get(pk=siparis.pk)
        if siparis.durum not in SatinAlmaSiparisi.ACIK_DURUMLAR:
            raise ValidationError(f"{siparis.siparis_no} açık bir sipariş değil ({siparis.get_durum_display()}).")
        if siparis.tedarikci_id != mal_kabul.tedarikci_id:
            raise ValidationError("Sipariş başka bir tedarikçiye ait.")
    if not mal_kabul.karantina_depo.aktif:
        raise ValidationError("Karantina deposu pasif.")

    mal_kabul.kaydeden = kullanici
    mal_kabul.save()

    for g in satirlar:
        m = g.malzeme
        if g.siparis_satiri is not None:
            if siparis is None or g.siparis_satiri.siparis_id != siparis.pk:
                raise ValidationError("Satır bu siparişe ait değil.")
            if g.siparis_satiri.malzeme_id != m.pk:
                raise ValidationError(f"Sipariş satırı ile malzeme uyuşmuyor: {m.kod}")
        hedef = g.hedef_depo or m.varsayilan_depo
        if hedef is None:
            raise ValidationError(f"{m.kod} için hedef depo seçiniz (varsayılan depo tanımlı değil).")
        birim = g.birim or m.birim
        ana = stok.ana_birime_cevir(m, g.miktar, birim)

        parti = None
        if m.parti_takibi:
            if not g.parti_no:
                raise ValidationError(f"{m.kod} parti takipli; tedarikçi lot numarası zorunludur.")
            parti = stok.parti_bul_veya_olustur(
                malzeme=m,
                parti_no=g.parti_no,
                uretim_tarihi=g.uretim_tarihi,
                skt=g.skt,
                tedarikci=mal_kabul.tedarikci.unvan,
            )
            if parti.skt and parti.skt < timezone.localdate():
                raise ValidationError(f"{m.kod} / {parti.parti_no}: SKT geçmiş ürün kabul edilemez.")

        kontrol_gerekli = m.giris_kontrolu
        stok.hareket_kaydet(
            tip=HTip.GIRIS,
            malzeme=m,
            parti=parti,
            hedef_depo=mal_kabul.karantina_depo if kontrol_gerekli else hedef,
            miktar=ana,
            tarih=mal_kabul.tarih,
            belge_no=mal_kabul.irsaliye_no,
            aciklama=f"Mal kabul {mal_kabul.kabul_no}",
            kullanici=kullanici,
        )
        MalKabulSatiri.objects.create(
            mal_kabul=mal_kabul,
            siparis_satiri=g.siparis_satiri,
            malzeme=m,
            parti=parti,
            miktar=g.miktar,
            birim=birim,
            ana_miktar=ana,
            hedef_depo=hedef,
            kalite_durumu=KD.BEKLIYOR if kontrol_gerekli else KD.ONAYLANDI,
        )
        if g.siparis_satiri is not None:
            SiparisSatiri.objects.filter(pk=g.siparis_satiri.pk).update(
                teslim_alinan=F("teslim_alinan") + ana
            )

    if siparis is not None:
        _siparis_durumu_guncelle(siparis)
    return mal_kabul


# --- Kalite kontrol ---------------------------------------------------------


@transaction.atomic
def kalite_kontrol_kaydet(*, satir: MalKabulSatiri, kontrol: KaliteKontrol, kullanici):
    """Kontrol sonucunu kaydeder; kabul edileni hedef depoya aktarır, reddedileni iade/imha eder."""
    satir = MalKabulSatiri.objects.select_for_update().select_related(
        "mal_kabul", "malzeme", "parti", "hedef_depo"
    ).get(pk=satir.pk)
    if satir.kalite_durumu != KD.BEKLIYOR:
        raise ValidationError("Bu satırın kalite kontrolü zaten yapılmış.")
    kabul, red = Decimal(kontrol.kabul_miktar), Decimal(kontrol.red_miktar)
    if kabul < 0 or red < 0:
        raise ValidationError("Miktarlar negatif olamaz.")
    if kabul + red != satir.ana_miktar:
        raise ValidationError(
            f"Kabul + red toplamı kabul edilen miktara ({satir.ana_miktar} {satir.malzeme.birim}) eşit olmalı."
        )
    if red > 0 and not kontrol.red_islemi:
        raise ValidationError("Red edilen miktar için red işlemi (iade / imha) seçiniz.")
    if red > 0 and not kontrol.red_nedeni:
        raise ValidationError("Red nedeni yazınız.")
    if kabul > 0 and not kontrol.tum_kontroller_uygun:
        raise ValidationError(
            "Uygun olmayan kontrol maddesi varken kabul yapılamaz; ilgili miktarı reddedin."
        )

    mk = satir.mal_kabul
    ortak = dict(malzeme=satir.malzeme, parti=satir.parti, kullanici=kullanici, belge_no=mk.irsaliye_no)
    hareketler = []
    if kabul > 0:
        hareketler.append(
            stok.hareket_kaydet(
                tip=HTip.TRANSFER,
                kaynak_depo=mk.karantina_depo,
                hedef_depo=satir.hedef_depo,
                miktar=kabul,
                aciklama=f"Kalite onayı {mk.kabul_no}",
                **ortak,
            )
        )
    if red > 0:
        iade = kontrol.red_islemi == KaliteKontrol.RedIslemi.IADE
        hareketler.append(
            stok.hareket_kaydet(
                tip=HTip.CIKIS if iade else HTip.FIRE,
                kaynak_depo=mk.karantina_depo,
                miktar=red,
                aciklama=f"{'Tedarikçiye iade' if iade else 'Kalite red - imha'} {mk.kabul_no}: {kontrol.red_nedeni}",
                **ortak,
            )
        )
        if iade and satir.siparis_satiri_id:
            # İade edilen miktar siparişten tekrar beklenir
            SiparisSatiri.objects.filter(pk=satir.siparis_satiri_id).update(
                teslim_alinan=F("teslim_alinan") - red
            )
            siparis = satir.siparis_satiri.siparis
            if siparis.durum in (Durum.TAMAMLANDI, Durum.KISMI):
                siparis.durum = Durum.KISMI
                siparis.save(update_fields=["durum"])

    kontrol.satir = satir
    kontrol.kontrol_eden = kullanici
    kontrol.save()
    kontrol.hareketler.set(hareketler)

    if red == 0:
        satir.kalite_durumu = KD.ONAYLANDI
    elif kabul == 0:
        satir.kalite_durumu = KD.RED
    else:
        satir.kalite_durumu = KD.KISMI_RED
    satir.save(update_fields=["kalite_durumu"])
    return kontrol


# --- Planlama ---------------------------------------------------------------


@dataclass
class IhtiyacSatiri:
    malzeme: Malzeme
    kullanilabilir: Decimal
    karantinada: Decimal
    acik_siparis: Decimal
    tedarikci_malzeme: TedarikciMalzeme | None
    ihtiyac: bool = False
    oneri: Decimal = Decimal("0")
    tahmini_teslim: object = None
    notlar: list = field(default_factory=list)

    @property
    def beklenen(self):
        return self.kullanilabilir + self.karantinada + self.acik_siparis


def ihtiyac_plani(tipler=(Malzeme.Tip.HAMMADDE, Malzeme.Tip.AMBALAJ), sadece_ihtiyac=True):
    """Kritik seviyeye göre satın alma ihtiyacı.

    beklenen = kullanılabilir stok + karantinada bekleyen + açık siparişte kalan
    beklenen <= minimum ise öneri = hedef (yoksa minimum) - beklenen
    """
    karantina = Q(depo__tip=Depo.Tip.KARANTINA)
    stoklar = {
        r["malzeme"]: r
        for r in StokBakiye.objects.values("malzeme").annotate(
            toplam=Sum("miktar"), karantina=Sum("miktar", filter=karantina)
        )
    }
    acik = dict(
        SiparisSatiri.objects.filter(siparis__durum__in=SatinAlmaSiparisi.ACIK_DURUMLAR)
        .values("malzeme")
        .annotate(k=Sum(F("ana_miktar") - F("teslim_alinan")))
        .values_list("malzeme", "k")
    )
    tercihler = {}
    for tm in TedarikciMalzeme.objects.filter(tedarikci__aktif=True).select_related("tedarikci").order_by(
        "-tercihli", "-tedarikci__onayli", "tedarik_suresi_gun"
    ):
        tercihler.setdefault(tm.malzeme_id, tm)

    sonuc = []
    bugun = timezone.localdate()
    malzemeler = Malzeme.objects.filter(aktif=True, tip__in=tipler).select_related("birim").order_by("kod")
    for m in malzemeler:
        r = stoklar.get(m.pk, {})
        toplam = r.get("toplam") or Decimal("0")
        kar = r.get("karantina") or Decimal("0")
        satir = IhtiyacSatiri(
            malzeme=m,
            kullanilabilir=toplam - kar,
            karantinada=kar,
            acik_siparis=max(acik.get(m.pk) or Decimal("0"), Decimal("0")),
            tedarikci_malzeme=tercihler.get(m.pk),
        )
        if m.min_stok > 0 and satir.beklenen <= m.min_stok:
            satir.ihtiyac = True
            hedef = m.hedef_stok if m.hedef_stok and m.hedef_stok > m.min_stok else m.min_stok
            satir.oneri = max(hedef - satir.beklenen, Decimal("0"))
            if satir.oneri == 0:
                # Beklenen tam minimumda ve hedef stok yok: önerilecek miktar hesaplanamaz
                satir.notlar.append("Hedef stok tanımlayın; öneri miktarı hesaplanamadı.")
        tm = satir.tedarikci_malzeme
        if tm:
            satir.tahmini_teslim = bugun + timedelta(days=tm.tedarik_suresi_gun)
            if not tm.tedarikci.onayli:
                satir.notlar.append("Tedarikçi onaylı değil.")
        elif satir.ihtiyac:
            satir.notlar.append("Tedarikçi tanımlı değil.")
        if not sadece_ihtiyac or satir.ihtiyac:
            sonuc.append(satir)
    return sonuc


@transaction.atomic
def onerilerden_siparis_olustur(oneriler: list[tuple[Malzeme, Decimal]], kullanici):
    """(malzeme, ana birim miktar) listesinden tercihli tedarikçiye göre taslak siparişler açar."""
    tercihler = {}
    for tm in TedarikciMalzeme.objects.filter(
        malzeme__in=[m for m, _ in oneriler], tedarikci__aktif=True
    ).select_related("tedarikci").order_by("-tercihli", "-tedarikci__onayli", "tedarik_suresi_gun"):
        tercihler.setdefault(tm.malzeme_id, tm)

    siparisler, atlananlar = {}, []
    bugun = timezone.localdate()
    for m, miktar in oneriler:
        if miktar <= 0:
            continue
        tm = tercihler.get(m.pk)
        if tm is None:
            atlananlar.append(m)
            continue
        sip = siparisler.get(tm.tedarikci_id)
        if sip is None:
            sip = SatinAlmaSiparisi.objects.create(
                tedarikci=tm.tedarikci,
                siparis_tarihi=bugun,
                aciklama="İhtiyaç planından oluşturuldu",
                olusturan=kullanici,
            )
            siparisler[tm.tedarikci_id] = sip
        sure = bugun + timedelta(days=tm.tedarik_suresi_gun)
        if sip.teslim_tarihi is None or sure > sip.teslim_tarihi:
            sip.teslim_tarihi = sure
            sip.save(update_fields=["teslim_tarihi"])
        SiparisSatiri.objects.create(
            siparis=sip,
            malzeme=m,
            miktar=miktar,
            birim=m.birim,
            ana_miktar=miktar,
            birim_fiyat=tm.son_fiyat,
        )
    return list(siparisler.values()), atlananlar
