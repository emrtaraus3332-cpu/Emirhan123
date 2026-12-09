from decimal import Decimal

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from stok.models import MIKTAR_ALANI, Birim, Depo, Malzeme, Parti, StokHareketi

FIYAT_ALANI = dict(max_digits=14, decimal_places=4)


class Tedarikci(models.Model):
    kod = models.CharField("Tedarikçi kodu", max_length=30, unique=True)
    unvan = models.CharField("Ünvan", max_length=200)
    vergi_dairesi = models.CharField("Vergi dairesi", max_length=100, blank=True)
    vergi_no = models.CharField("Vergi no", max_length=20, blank=True)
    yetkili_kisi = models.CharField("Yetkili kişi", max_length=100, blank=True)
    telefon = models.CharField("Telefon", max_length=30, blank=True)
    eposta = models.EmailField("E-posta", blank=True)
    adres = models.TextField("Adres", blank=True)
    onayli = models.BooleanField(
        "Onaylı tedarikçi",
        default=False,
        help_text="Gıda güvenliği onaylı tedarikçi listesinde mi? Onaysız tedarikçiye sipariş verilemez.",
    )
    sertifikalar = models.CharField(
        "Sertifikalar", max_length=255, blank=True, help_text="Örn: ISO 22000, FSSC 22000, Helal"
    )
    son_denetim = models.DateField("Son denetim tarihi", null=True, blank=True)
    notlar = models.TextField("Notlar", blank=True)
    aktif = models.BooleanField("Aktif", default=True)

    class Meta:
        verbose_name = "Tedarikçi"
        verbose_name_plural = "Tedarikçiler"
        ordering = ["unvan"]

    def __str__(self):
        return f"{self.kod} - {self.unvan}"

    def get_absolute_url(self):
        return reverse("hammadde:tedarikci_detay", args=[self.pk])


class TedarikciMalzeme(models.Model):
    """Hangi tedarikçi hangi malzemeyi, hangi sürede ve fiyatla veriyor."""

    tedarikci = models.ForeignKey(Tedarikci, on_delete=models.CASCADE, related_name="malzemeler")
    malzeme = models.ForeignKey(
        Malzeme, verbose_name="Malzeme", on_delete=models.PROTECT, related_name="tedarikciler"
    )
    tedarikci_kodu = models.CharField("Tedarikçi ürün kodu", max_length=50, blank=True)
    tedarik_suresi_gun = models.PositiveIntegerField("Tedarik süresi (gün)", default=0)
    son_fiyat = models.DecimalField(
        "Son birim fiyat (ana birim)", null=True, blank=True, **FIYAT_ALANI
    )
    tercihli = models.BooleanField(
        "Tercihli", default=False, help_text="Sipariş önerisinde bu tedarikçi kullanılır."
    )

    class Meta:
        verbose_name = "Tedarikçi malzemesi"
        verbose_name_plural = "Tedarikçi malzemeleri"
        constraints = [
            models.UniqueConstraint(fields=["tedarikci", "malzeme"], name="tedarikci_malzeme_benzersiz")
        ]

    def __str__(self):
        return f"{self.tedarikci.kod} / {self.malzeme.kod}"


class SatinAlmaSiparisi(models.Model):
    class Durum(models.TextChoices):
        TASLAK = "TASLAK", "Taslak"
        ONAYLANDI = "ONAYLANDI", "Onaylandı"
        KISMI = "KISMI", "Kısmi teslim"
        TAMAMLANDI = "TAMAMLANDI", "Tamamlandı"
        IPTAL = "IPTAL", "İptal"

    ACIK_DURUMLAR = (Durum.ONAYLANDI, Durum.KISMI)

    siparis_no = models.CharField("Sipariş no", max_length=20, unique=True, null=True, editable=False)
    tedarikci = models.ForeignKey(
        Tedarikci, verbose_name="Tedarikçi", on_delete=models.PROTECT, related_name="siparisler"
    )
    siparis_tarihi = models.DateField("Sipariş tarihi", default=timezone.localdate)
    teslim_tarihi = models.DateField("Beklenen teslim tarihi", null=True, blank=True)
    durum = models.CharField(
        "Durum", max_length=20, choices=Durum.choices, default=Durum.TASLAK, editable=False
    )
    aciklama = models.TextField("Açıklama", blank=True)
    olusturan = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    onaylayan = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    onay_zamani = models.DateTimeField(null=True, editable=False)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Satın alma siparişi"
        verbose_name_plural = "Satın alma siparişleri"
        ordering = ["-siparis_tarihi", "-id"]
        permissions = [("siparis_onayla", "Satın alma siparişini onaylayabilir")]

    def __str__(self):
        return f"{self.siparis_no} - {self.tedarikci.unvan}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.siparis_no:
            self.siparis_no = f"SA{self.siparis_tarihi:%y}-{self.pk:05d}"
            super().save(update_fields=["siparis_no"])

    def get_absolute_url(self):
        return reverse("hammadde:siparis_detay", args=[self.pk])

    @property
    def toplam_tutar(self):
        return sum((s.tutar for s in self.satirlar.all() if s.tutar is not None), Decimal("0"))

    @property
    def gecikmede(self):
        return (
            self.durum in self.ACIK_DURUMLAR
            and self.teslim_tarihi is not None
            and self.teslim_tarihi < timezone.localdate()
        )


class SiparisSatiri(models.Model):
    siparis = models.ForeignKey(SatinAlmaSiparisi, on_delete=models.CASCADE, related_name="satirlar")
    malzeme = models.ForeignKey(Malzeme, verbose_name="Malzeme", on_delete=models.PROTECT)
    miktar = models.DecimalField("Miktar", **MIKTAR_ALANI)
    birim = models.ForeignKey(Birim, verbose_name="Birim", on_delete=models.PROTECT)
    birim_fiyat = models.DecimalField("Birim fiyat", null=True, blank=True, **FIYAT_ALANI)
    ana_miktar = models.DecimalField("Miktar (ana birim)", editable=False, **MIKTAR_ALANI)
    teslim_alinan = models.DecimalField(
        "Teslim alınan (ana birim)", default=Decimal("0"), editable=False, **MIKTAR_ALANI
    )

    class Meta:
        verbose_name = "Sipariş satırı"
        verbose_name_plural = "Sipariş satırları"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(miktar__gt=0), name="siparis_miktar_pozitif")
        ]

    def __str__(self):
        return f"{self.siparis.siparis_no} / {self.malzeme.kod}"

    @property
    def kalan(self):
        return max(self.ana_miktar - self.teslim_alinan, Decimal("0"))

    @property
    def tutar(self):
        if self.birim_fiyat is None:
            return None
        return self.miktar * self.birim_fiyat


class MalKabul(models.Model):
    kabul_no = models.CharField("Kabul no", max_length=20, unique=True, null=True, editable=False)
    tedarikci = models.ForeignKey(
        Tedarikci, verbose_name="Tedarikçi", on_delete=models.PROTECT, related_name="mal_kabulleri"
    )
    siparis = models.ForeignKey(
        SatinAlmaSiparisi,
        verbose_name="Sipariş",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mal_kabulleri",
    )
    tarih = models.DateTimeField("Kabul tarihi", default=timezone.now)
    irsaliye_no = models.CharField("İrsaliye no", max_length=50)
    arac_plaka = models.CharField("Araç plakası", max_length=20, blank=True)
    arac_sicaklik = models.DecimalField(
        "Araç kasa sıcaklığı (°C)", max_digits=5, decimal_places=1, null=True, blank=True
    )
    karantina_depo = models.ForeignKey(
        Depo,
        verbose_name="Karantina / kabul alanı",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Kalite kontrolü gereken malzemeler onaya kadar burada bekler.",
    )
    aciklama = models.TextField("Açıklama", blank=True)
    kaydeden = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+", editable=False
    )
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Mal kabul"
        verbose_name_plural = "Mal kabuller"
        ordering = ["-tarih", "-id"]

    def __str__(self):
        return f"{self.kabul_no} - {self.tedarikci.unvan}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.kabul_no:
            self.kabul_no = f"MK{timezone.localtime(self.tarih):%y}-{self.pk:05d}"
            super().save(update_fields=["kabul_no"])

    def get_absolute_url(self):
        return reverse("hammadde:malkabul_detay", args=[self.pk])


class MalKabulSatiri(models.Model):
    class KaliteDurumu(models.TextChoices):
        BEKLIYOR = "BEKLIYOR", "Kalite onayı bekliyor"
        ONAYLANDI = "ONAYLANDI", "Kabul edildi"
        KISMI_RED = "KISMI_RED", "Kısmi red"
        RED = "RED", "Reddedildi"

    mal_kabul = models.ForeignKey(MalKabul, on_delete=models.CASCADE, related_name="satirlar")
    siparis_satiri = models.ForeignKey(
        SiparisSatiri, null=True, blank=True, on_delete=models.PROTECT, related_name="teslimatlar"
    )
    malzeme = models.ForeignKey(Malzeme, verbose_name="Malzeme", on_delete=models.PROTECT)
    parti = models.ForeignKey(Parti, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    miktar = models.DecimalField("Miktar", **MIKTAR_ALANI)
    birim = models.ForeignKey(Birim, verbose_name="Birim", on_delete=models.PROTECT)
    ana_miktar = models.DecimalField("Miktar (ana birim)", **MIKTAR_ALANI)
    hedef_depo = models.ForeignKey(
        Depo, verbose_name="Hedef depo", on_delete=models.PROTECT, related_name="+"
    )
    kalite_durumu = models.CharField(
        "Kalite durumu", max_length=20, choices=KaliteDurumu.choices, default=KaliteDurumu.BEKLIYOR
    )

    class Meta:
        verbose_name = "Mal kabul satırı"
        verbose_name_plural = "Mal kabul satırları"
        ordering = ["id"]

    def __str__(self):
        return f"{self.mal_kabul.kabul_no} / {self.malzeme.kod}"

    @property
    def kalan_raf_omru_yuzde(self):
        """Kabul anında kalan raf ömrü yüzdesi (üretim ve SKT biliniyorsa)."""
        p = self.parti
        if not p or not p.skt or not p.uretim_tarihi or p.skt <= p.uretim_tarihi:
            return None
        toplam = (p.skt - p.uretim_tarihi).days
        kalan = (p.skt - timezone.localtime(self.mal_kabul.tarih).date()).days
        return max(0, round(100 * kalan / toplam))


class KaliteKontrol(models.Model):
    class RedIslemi(models.TextChoices):
        IADE = "IADE", "Tedarikçiye iade"
        IMHA = "IMHA", "İmha (fire)"

    satir = models.OneToOneField(MalKabulSatiri, on_delete=models.PROTECT, related_name="kalite_kontrol")
    tarih = models.DateTimeField("Kontrol tarihi", default=timezone.now)
    kontrol_eden = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    ambalaj_uygun = models.BooleanField("Ambalaj sağlam / temiz", default=False)
    etiket_uygun = models.BooleanField("Etiket bilgileri (lot, SKT, içerik) uygun", default=False)
    sicaklik_uygun = models.BooleanField("Sıcaklık uygun", default=False)
    duyusal_uygun = models.BooleanField("Görünüm / koku / renk uygun", default=False)
    belge_uygun = models.BooleanField("Analiz sertifikası / belgeler tam", default=False)
    olculen_sicaklik = models.DecimalField(
        "Ölçülen ürün sıcaklığı (°C)", max_digits=5, decimal_places=1, null=True, blank=True
    )
    kabul_miktar = models.DecimalField("Kabul edilen (ana birim)", **MIKTAR_ALANI)
    red_miktar = models.DecimalField("Reddedilen (ana birim)", **MIKTAR_ALANI)
    red_islemi = models.CharField("Red işlemi", max_length=10, choices=RedIslemi.choices, blank=True)
    red_nedeni = models.CharField("Red nedeni", max_length=255, blank=True)
    notlar = models.TextField("Notlar", blank=True)
    hareketler = models.ManyToManyField(StokHareketi, blank=True, related_name="+")

    class Meta:
        verbose_name = "Giriş kalite kontrolü"
        verbose_name_plural = "Giriş kalite kontrolleri"
        permissions = [("kalite_onay", "Giriş kalite kontrolü yapabilir")]

    def __str__(self):
        return f"KK {self.satir}"

    KONTROL_ALANLARI = ["ambalaj_uygun", "etiket_uygun", "sicaklik_uygun", "duyusal_uygun", "belge_uygun"]

    @property
    def tum_kontroller_uygun(self):
        return all(getattr(self, a) for a in self.KONTROL_ALANLARI)
