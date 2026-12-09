from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone

MIKTAR_ALANI = dict(max_digits=14, decimal_places=3)


class Birim(models.Model):
    """Ölçü birimi: kg, lt, adet, koli..."""

    kod = models.CharField("Kod", max_length=10, unique=True)
    ad = models.CharField("Ad", max_length=50)

    class Meta:
        verbose_name = "Birim"
        verbose_name_plural = "Birimler"
        ordering = ["kod"]

    def __str__(self):
        return self.kod


class Kategori(models.Model):
    ad = models.CharField("Ad", max_length=100, unique=True)
    ust_kategori = models.ForeignKey(
        "self",
        verbose_name="Üst kategori",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="alt_kategoriler",
    )

    class Meta:
        verbose_name = "Kategori"
        verbose_name_plural = "Kategoriler"
        ordering = ["ad"]

    def __str__(self):
        if self.ust_kategori_id:
            return f"{self.ust_kategori} / {self.ad}"
        return self.ad


class Depo(models.Model):
    class Tip(models.TextChoices):
        HAMMADDE = "HAMMADDE", "Hammadde deposu"
        MAMUL = "MAMUL", "Mamul deposu"
        AMBALAJ = "AMBALAJ", "Ambalaj deposu"
        SOGUK = "SOGUK", "Soğuk hava deposu (+)"
        DONUK = "DONUK", "Donuk depo (-)"
        KARANTINA = "KARANTINA", "Karantina / Red alanı"
        GENEL = "GENEL", "Genel depo"

    kod = models.CharField("Depo kodu", max_length=20, unique=True)
    ad = models.CharField("Depo adı", max_length=100)
    tip = models.CharField("Depo tipi", max_length=20, choices=Tip.choices, default=Tip.GENEL)
    sicaklik_min = models.DecimalField(
        "Min. sıcaklık (°C)", max_digits=5, decimal_places=1, null=True, blank=True
    )
    sicaklik_max = models.DecimalField(
        "Maks. sıcaklık (°C)", max_digits=5, decimal_places=1, null=True, blank=True
    )
    adres = models.CharField("Adres / Konum", max_length=255, blank=True)
    aktif = models.BooleanField("Aktif", default=True)

    class Meta:
        verbose_name = "Depo"
        verbose_name_plural = "Depolar"
        ordering = ["kod"]

    def __str__(self):
        return f"{self.kod} - {self.ad}"

    def clean(self):
        if (
            self.sicaklik_min is not None
            and self.sicaklik_max is not None
            and self.sicaklik_min > self.sicaklik_max
        ):
            raise ValidationError("Min. sıcaklık maks. sıcaklıktan büyük olamaz.")


class Malzeme(models.Model):
    """Stokta tutulan her kalem: hammadde, yarı mamul, mamul, ambalaj..."""

    class Tip(models.TextChoices):
        HAMMADDE = "HAMMADDE", "Hammadde"
        YARI_MAMUL = "YARI_MAMUL", "Yarı mamul"
        MAMUL = "MAMUL", "Mamul (bitmiş ürün)"
        AMBALAJ = "AMBALAJ", "Ambalaj malzemesi"
        YARDIMCI = "YARDIMCI", "Yardımcı malzeme / Sarf"

    kod = models.CharField("Malzeme kodu", max_length=30, unique=True)
    ad = models.CharField("Malzeme adı", max_length=150)
    tip = models.CharField("Malzeme tipi", max_length=20, choices=Tip.choices)
    kategori = models.ForeignKey(
        Kategori, verbose_name="Kategori", null=True, blank=True, on_delete=models.PROTECT
    )
    birim = models.ForeignKey(
        Birim,
        verbose_name="Ana birim (stok birimi)",
        on_delete=models.PROTECT,
        help_text="Stok bu birimde tutulur. Koli, adet gibi diğer birimler dönüşüm olarak eklenir.",
    )
    barkod = models.CharField("Barkod", max_length=50, blank=True)
    min_stok = models.DecimalField(
        "Minimum stok (kritik seviye)", default=Decimal("0"), **MIKTAR_ALANI
    )
    hedef_stok = models.DecimalField(
        "Hedef stok",
        null=True,
        blank=True,
        help_text="Sipariş önerisinde ulaşılacak seviye. Boşsa minimum stok kullanılır.",
        **MIKTAR_ALANI,
    )
    raf_omru_gun = models.PositiveIntegerField(
        "Raf ömrü (gün)", null=True, blank=True, help_text="Boş bırakılırsa SKT elle girilir."
    )
    saklama_kosulu = models.CharField(
        "Saklama koşulu", max_length=150, blank=True, help_text="Örn: +2/+8 °C, kuru ve serin yer"
    )
    alerjen_bilgisi = models.CharField("Alerjen bilgisi", max_length=255, blank=True)
    parti_takibi = models.BooleanField(
        "Parti/Lot takibi", default=True, help_text="Gıda izlenebilirliği için önerilir."
    )
    giris_kontrolu = models.BooleanField(
        "Giriş kalite kontrolü",
        default=True,
        help_text="İşaretliyse mal kabulde karantinaya alınır, kalite onayından sonra depoya geçer.",
    )
    varsayilan_depo = models.ForeignKey(
        "Depo",
        verbose_name="Varsayılan depo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    aktif = models.BooleanField("Aktif", default=True)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Malzeme"
        verbose_name_plural = "Malzemeler"
        ordering = ["kod"]

    def __str__(self):
        return f"{self.kod} - {self.ad}"

    def get_absolute_url(self):
        return reverse("stok:malzeme_detay", args=[self.pk])

    @property
    def toplam_stok(self):
        toplam = self.bakiyeler.aggregate(t=models.Sum("miktar"))["t"]
        return toplam or Decimal("0")


class MalzemeBirimi(models.Model):
    """Alternatif birim dönüşümü: 1 [birim] = katsayi x [malzeme ana birimi].

    Örn. ana birim ADET, 1 KOLI = 24 ADET.
    """

    malzeme = models.ForeignKey(Malzeme, on_delete=models.CASCADE, related_name="birimler")
    birim = models.ForeignKey(Birim, verbose_name="Birim", on_delete=models.PROTECT)
    katsayi = models.DecimalField(
        "Ana birim karşılığı", max_digits=14, decimal_places=6,
        help_text="1 bu birim kaç ana birim eder?",
    )

    class Meta:
        verbose_name = "Malzeme birim dönüşümü"
        verbose_name_plural = "Malzeme birim dönüşümleri"
        constraints = [
            models.UniqueConstraint(fields=["malzeme", "birim"], name="malzeme_birim_benzersiz"),
            models.CheckConstraint(condition=models.Q(katsayi__gt=0), name="katsayi_pozitif"),
        ]

    def __str__(self):
        return f"1 {self.birim} = {self.katsayi.normalize():f} {self.malzeme.birim}"

    def clean(self):
        if self.malzeme_id and self.birim_id and self.birim_id == self.malzeme.birim_id:
            raise ValidationError("Ana birim ayrıca dönüşüm olarak eklenemez.")


class Parti(models.Model):
    """Lot / parti: izlenebilirlik ve SKT takibi için."""

    malzeme = models.ForeignKey(
        Malzeme, verbose_name="Malzeme", on_delete=models.PROTECT, related_name="partiler"
    )
    parti_no = models.CharField("Parti / Lot no", max_length=50)
    uretim_tarihi = models.DateField("Üretim tarihi", null=True, blank=True)
    skt = models.DateField("Son kullanma tarihi (SKT/TETT)", null=True, blank=True)
    tedarikci = models.CharField("Tedarikçi", max_length=150, blank=True)
    notlar = models.TextField("Notlar", blank=True)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Parti"
        verbose_name_plural = "Partiler"
        ordering = ["skt", "parti_no"]
        constraints = [
            models.UniqueConstraint(fields=["malzeme", "parti_no"], name="parti_malzeme_benzersiz")
        ]

    def __str__(self):
        if self.skt:
            return f"{self.parti_no} (SKT {self.skt:%d.%m.%Y})"
        return self.parti_no

    def clean(self):
        if self.uretim_tarihi and self.skt and self.skt < self.uretim_tarihi:
            raise ValidationError("SKT üretim tarihinden önce olamaz.")

    @property
    def kalan_gun(self):
        if not self.skt:
            return None
        return (self.skt - timezone.localdate()).days


class StokBakiye(models.Model):
    """Malzeme + parti + depo bazında anlık stok. Yalnızca servis katmanı günceller."""

    malzeme = models.ForeignKey(Malzeme, on_delete=models.PROTECT, related_name="bakiyeler")
    parti = models.ForeignKey(
        Parti, null=True, blank=True, on_delete=models.PROTECT, related_name="bakiyeler"
    )
    depo = models.ForeignKey(Depo, on_delete=models.PROTECT, related_name="bakiyeler")
    miktar = models.DecimalField("Miktar", default=Decimal("0"), **MIKTAR_ALANI)
    guncelleme = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Stok bakiyesi"
        verbose_name_plural = "Stok bakiyeleri"
        constraints = [
            models.UniqueConstraint(
                fields=["malzeme", "parti", "depo"],
                condition=models.Q(parti__isnull=False),
                name="bakiye_partili_benzersiz",
            ),
            models.UniqueConstraint(
                fields=["malzeme", "depo"],
                condition=models.Q(parti__isnull=True),
                name="bakiye_partisiz_benzersiz",
            ),
            models.CheckConstraint(
                condition=models.Q(miktar__gte=0), name="bakiye_negatif_olamaz"
            ),
        ]

    def __str__(self):
        return f"{self.malzeme} / {self.parti or '-'} / {self.depo}: {self.miktar}"


class StokHareketi(models.Model):
    """Değiştirilemez stok defteri kaydı. Düzeltme ters hareketle yapılır."""

    class Tip(models.TextChoices):
        GIRIS = "GIRIS", "Giriş"
        CIKIS = "CIKIS", "Çıkış"
        TRANSFER = "TRANSFER", "Depolar arası transfer"
        FIRE = "FIRE", "Fire / İmha"
        SAYIM_FAZLA = "SAYIM_FAZLA", "Sayım fazlası"
        SAYIM_EKSIK = "SAYIM_EKSIK", "Sayım eksiği"

    # Hangi tipte hangi depo alanı zorunlu
    KAYNAK_GEREKLI = {Tip.CIKIS, Tip.TRANSFER, Tip.FIRE, Tip.SAYIM_EKSIK}
    HEDEF_GEREKLI = {Tip.GIRIS, Tip.TRANSFER, Tip.SAYIM_FAZLA}

    tip = models.CharField("Hareket tipi", max_length=20, choices=Tip.choices)
    tarih = models.DateTimeField("Tarih", default=timezone.now)
    malzeme = models.ForeignKey(
        Malzeme, verbose_name="Malzeme", on_delete=models.PROTECT, related_name="hareketler"
    )
    parti = models.ForeignKey(
        Parti,
        verbose_name="Parti",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="hareketler",
    )
    kaynak_depo = models.ForeignKey(
        Depo,
        verbose_name="Kaynak depo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cikis_hareketleri",
    )
    hedef_depo = models.ForeignKey(
        Depo,
        verbose_name="Hedef depo",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="giris_hareketleri",
    )
    miktar = models.DecimalField("Miktar", **MIKTAR_ALANI)
    belge_no = models.CharField("Belge no (irsaliye, fiş...)", max_length=50, blank=True)
    aciklama = models.CharField("Açıklama", max_length=255, blank=True)
    kullanici = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Kaydeden",
        null=True,
        on_delete=models.SET_NULL,
        related_name="stok_hareketleri",
    )
    kayit_zamani = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Stok hareketi"
        verbose_name_plural = "Stok hareketleri"
        ordering = ["-tarih", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(miktar__gt=0), name="hareket_miktar_pozitif")
        ]

    def __str__(self):
        return f"{self.get_tip_display()} - {self.malzeme.kod} - {self.miktar}"
