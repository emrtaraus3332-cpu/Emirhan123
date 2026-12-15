"""
Excel'den malzeme (stok kartı) ve açılış stoğu aktarımı.

Beklenen sütunlar (başlık satırı; büyük/küçük harf ve boşluk/alt çizgi farkı önemsiz):
    STOK_KODU | STOK_ADI | MIKTAR | BIRIM

- Olmayan malzeme kartı açılır, var olanın adı güncellenir.
- Malzeme tipi stok kodunun önekinden tahmin edilir (sonradan kartta değiştirilebilir).
- "Stok miktarını aktar" seçilirse seçilen depodaki stok Excel'deki miktara getirilir:
  depoda stok yoksa "Açılış stoğu" girişi, varsa fark kadar sayım düzeltmesi yapılır.
  Bu sayede aynı dosya tekrar aktarılırsa stok iki kez girilmez.
"""

import re
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from . import services
from .models import Birim, Malzeme, StokHareketi

ACILIS_PARTI_NO = "ACILIS"

# Excel'deki birim yazımı -> sistemdeki birim kodu
BIRIM_ESLESME = {
    "AD": "ADET", "ADT": "ADET", "ADET": "ADET", "PCS": "ADET",
    "KG": "KG", "KGM": "KG", "KILO": "KG",
    "GR": "GR", "G": "GR",
    "LT": "LT", "L": "LT", "LITRE": "LT",
    "KOLI": "KOLI", "KL": "KOLI",
    "PAKET": "PAKET", "PK": "PAKET",
    "CUVAL": "CUVAL",
    "PALET": "PALET",
}

BASLIKLAR = {
    "kod": {"STOKKODU", "KOD", "MALZEMEKODU", "URUNKODU"},
    "ad": {"STOKADI", "AD", "ADI", "MALZEMEADI", "URUNADI", "ACIKLAMA"},
    "miktar": {"MIKTAR", "STOK", "STOKMIKTARI", "BAKIYE"},
    "birim": {"BIRIM", "OLCUBIRIMI"},
}

_TR = str.maketrans("İIıŞşĞğÜüÖöÇç", "IIISSGGUUOOCC")


def _sade(metin) -> str:
    """Karşılaştırma için: Türkçe karakterleri sadeleştirir, harf/rakam dışını atar, büyük harf."""
    return re.sub(r"[^A-Z0-9]", "", str(metin or "").translate(_TR).upper())


def tip_tahmin(kod: str) -> str:
    """Stok kodu önekine göre malzeme tipi tahmini."""
    k = _sade(kod)
    if k.startswith("H"):
        return Malzeme.Tip.HAMMADDE
    if k.startswith(("PLT", "P0")) or re.match(r"^P\d", k):
        return Malzeme.Tip.YARDIMCI
    if k.startswith(("TK", "TV", "KK", "PLASTIK", "AMB")) or re.match(r"^T\d", k):
        return Malzeme.Tip.AMBALAJ
    if k.startswith(("M", "U")):
        return Malzeme.Tip.MAMUL
    return Malzeme.Tip.YARDIMCI


def birim_kodu(ham) -> str:
    s = _sade(ham)
    return BIRIM_ESLESME.get(s, s[:10] or "ADET")


def _miktar(deger) -> Decimal | None:
    if deger is None or deger == "":
        return None
    if isinstance(deger, (int, float)):
        d = Decimal(str(deger))
    else:
        metin = str(deger).strip().replace(" ", "")
        if "," in metin:  # 1.234,5 biçimi
            metin = metin.replace(".", "").replace(",", ".")
        try:
            d = Decimal(metin)
        except InvalidOperation:
            raise ValueError(f"Miktar sayı değil: {deger!r}")
    return d.quantize(services.MIKTAR_HASSASIYET, rounding=ROUND_HALF_UP)


@dataclass
class AktarimSatiri:
    satir_no: int
    kod: str
    ad: str
    miktar: str | None  # session'da saklanabilsin diye metin
    birim: str
    tip: str
    durum: str = ""  # YENI / MEVCUT / HATA
    hata: str = ""

    @property
    def miktar_dec(self):
        return Decimal(self.miktar) if self.miktar is not None else None


@dataclass
class AktarimSonucu:
    yeni: int = 0
    guncellenen: int = 0
    stok_giris: int = 0
    stok_duzeltme: int = 0
    degismeyen_stok: int = 0
    hatalar: list = field(default_factory=list)


def excel_oku(dosya) -> list[AktarimSatiri]:
    """Excel dosyasını okur, her satırı doğrular. Kaydetmez."""
    try:
        from openpyxl import load_workbook
    except ImportError as e:  # pragma: no cover
        raise ValidationError("Excel okumak için 'openpyxl' paketi kurulu olmalı.") from e
    try:
        wb = load_workbook(dosya, read_only=True, data_only=True)
    except Exception as e:
        raise ValidationError(f"Dosya Excel (.xlsx) olarak okunamadı: {e}") from e
    ws = wb.worksheets[0]
    satirlar = ws.iter_rows(values_only=True)

    sutun = {}
    baslik_no = 0
    for baslik_no, satir in enumerate(satirlar, start=1):
        adlar = [_sade(h) for h in satir]
        for anahtar, secenekler in BASLIKLAR.items():
            for i, ad in enumerate(adlar):
                if ad in secenekler and anahtar not in sutun:
                    sutun[anahtar] = i
        if "kod" in sutun and "ad" in sutun:
            break
        sutun = {}
        if baslik_no >= 10:
            break
    if "kod" not in sutun or "ad" not in sutun:
        raise ValidationError("Başlık satırı bulunamadı. En az STOK_KODU ve STOK_ADI sütunları olmalı.")

    mevcut_kodlar = set(Malzeme.objects.values_list("kod", flat=True))
    gorulen = set()
    sonuc = []
    for no, satir in enumerate(satirlar, start=baslik_no + 1):
        def al(anahtar):
            i = sutun.get(anahtar)
            return satir[i] if i is not None and i < len(satir) else None

        kod = str(al("kod") or "").strip()
        ad = re.sub(r"\s+", " ", str(al("ad") or "")).strip()
        if not kod and not ad:
            continue
        s = AktarimSatiri(
            satir_no=no, kod=kod[:30], ad=ad[:150], miktar=None,
            birim=birim_kodu(al("birim")), tip=tip_tahmin(kod),
        )
        try:
            m = _miktar(al("miktar"))
            s.miktar = None if m is None else str(m)
            if not kod:
                raise ValueError("Stok kodu boş.")
            if len(kod) > 30:
                raise ValueError("Stok kodu 30 karakterden uzun.")
            if not ad:
                raise ValueError("Stok adı boş.")
            if kod in gorulen:
                raise ValueError("Bu stok kodu dosyada birden fazla kez geçiyor.")
            if m is not None and m < 0:
                raise ValueError("Miktar negatif olamaz.")
        except ValueError as e:
            s.durum, s.hata = "HATA", str(e)
        else:
            s.durum = "MEVCUT" if kod in mevcut_kodlar else "YENI"
        gorulen.add(kod)
        sonuc.append(s)
    wb.close()
    return sonuc


def satirlari_sakla(satirlar):
    return [asdict(s) for s in satirlar]


def satirlari_yukle(veri):
    return [AktarimSatiri(**d) for d in veri]


def _birim(kod):
    birim, _ = Birim.objects.get_or_create(kod=kod, defaults={"ad": kod.title()})
    return birim


@transaction.atomic
def ice_aktar(satirlar, *, depo=None, stok_aktar=False, kullanici=None, tarih=None) -> AktarimSonucu:
    """Doğrulanmış satırları kaydeder. Hatalı satırlar atlanır."""
    if stok_aktar and depo is None:
        raise ValidationError("Stok miktarını aktarmak için depo seçilmelidir.")
    sonuc = AktarimSonucu()
    for s in satirlar:
        if s.durum == "HATA":
            sonuc.hatalar.append(f"Satır {s.satir_no} ({s.kod or '-'}): {s.hata}")
            continue
        malzeme = Malzeme.objects.filter(kod=s.kod).first()
        if malzeme is None:
            partili = s.tip in (Malzeme.Tip.HAMMADDE, Malzeme.Tip.MAMUL)
            malzeme = Malzeme.objects.create(
                kod=s.kod,
                ad=s.ad,
                tip=s.tip,
                birim=_birim(s.birim),
                parti_takibi=partili,
                giris_kontrolu=s.tip == Malzeme.Tip.HAMMADDE,
                varsayilan_depo=depo,
            )
            sonuc.yeni += 1
        elif malzeme.ad != s.ad:
            malzeme.ad = s.ad
            malzeme.save(update_fields=["ad"])
            sonuc.guncellenen += 1

        miktar = s.miktar_dec
        if not stok_aktar or miktar is None:
            continue
        if malzeme.birim.kod != s.birim:
            sonuc.hatalar.append(
                f"Satır {s.satir_no} ({s.kod}): birim uyuşmuyor (dosyada {s.birim}, kartta "
                f"{malzeme.birim.kod}); stok aktarılmadı."
            )
            continue
        if not malzeme.aktif:
            sonuc.hatalar.append(f"Satır {s.satir_no} ({s.kod}): malzeme pasif; stok aktarılmadı.")
            continue
        parti = None
        if malzeme.parti_takibi:
            parti = services.parti_bul_veya_olustur(malzeme=malzeme, parti_no=ACILIS_PARTI_NO)
        mevcut = services.mevcut_miktar(malzeme, depo, parti)
        if mevcut == miktar:
            sonuc.degismeyen_stok += 1
        elif mevcut == 0:
            services.hareket_kaydet(
                tip=StokHareketi.Tip.GIRIS, malzeme=malzeme, parti=parti, hedef_depo=depo,
                miktar=miktar, tarih=tarih, belge_no="AÇILIŞ",
                aciklama="Excel'den açılış stoğu", kullanici=kullanici,
            )
            sonuc.stok_giris += 1
        else:
            services.sayim_kaydet(
                malzeme=malzeme, depo=depo, parti=parti, sayilan_miktar=miktar,
                kullanici=kullanici, aciklama=f"Excel aktarımı: {mevcut} -> {miktar}",
            )
            sonuc.stok_duzeltme += 1
    return sonuc
