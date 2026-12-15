from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.templatetags.sayi import sayi
from stok.models import MIKTAR_ALANI, Birim, Depo, Malzeme, Parti, StokHareketi


class Arac(models.Model):
    class Tip(models.TextChoices):
        TIR = "TIR", "Tır"
        KAMYON = "KAMYON", "Kamyon"
        KAMYONET = "KAMYONET", "Kamyonet"
        PANELVAN = "PANELVAN", "Panelvan"
        FRIGORIFIK = "FRIGORIFIK", "Frigorifik (soğutmalı)"
        DIGER = "DIGER", "Diğer"

    plaka = models.CharField("Plaka", max_length=20, unique=True)
    tip = models.CharField("Araç tipi", max_length=20, choices=Tip.choices, default=Tip.KAMYON)
    sofor = models.CharField("Şoför", max_length=100, blank=True)
    telefon = models.CharField("Şoför telefonu", max_length=30, blank=True)
    firma = models.CharField(
        "Nakliye firması", max_length=150, blank=True, help_text="Kendi aracımızsa boş bırakın."
    )
    kapasite_palet = models.PositiveIntegerField("Kapasite (palet)", null=True, blank=True)
    kapasite_kg = models.PositiveIntegerField("Kapasite (kg)", null=True, blank=True)
    aktif = models.BooleanField("Aktif", default=True)

    class Meta:
        verbose_name = "Araç"
        verbose_name_plural = "Araçlar"
        ordering = ["plaka"]

    def __str__(self):
        return self.plaka

    def save(self, *args, **kwargs):
        self.plaka = " ".join(self.plaka.upper().split())
        super().save(*args, **kwargs)


class Yukleme(models.Model):
    """Bir araca bir seferde yüklenen ürünler (yükleme fişi)."""

    class Durum(models.TextChoices):
        TASLAK = "TASLAK", "Taslak (planlandı)"
        YUKLENDI = "YUKLENDI", "Yüklendi"
        IPTAL = "IPTAL", "İptal"

    yukleme_no = models.CharField("Yükleme no", max_length=20, unique=True, null=True, editable=False)
    tarih = models.DateField("Yükleme tarihi", default=timezone.localdate, db_index=True)
    arac = models.ForeignKey(Arac, verbose_name="Araç", on_delete=models.PROTECT, related_name="yuklemeler")
    sofor = models.CharField("Şoför", max_length=100, blank=True, help_text="Boşsa araç kartındaki şoför.")
    musteri = models.CharField("Müşteri / Varış yeri", max_length=200, blank=True)
    irsaliye_no = models.CharField("İrsaliye no", max_length=50, blank=True)
    kaynak_depo = models.ForeignKey(
        Depo, verbose_name="Çıkış deposu", on_delete=models.PROTECT, related_name="yuklemeler"
    )
    durum = models.CharField("Durum", max_length=10, choices=Durum.choices, default=Durum.TASLAK)
    aciklama = models.CharField("Açıklama", max_length=255, blank=True)
    olusturan = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    onaylayan = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    yukleme_zamani = models.DateTimeField("Yükleme onay zamanı", null=True, blank=True)
    olusturma = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Araç yüklemesi"
        verbose_name_plural = "Araç yüklemeleri"
        ordering = ["-tarih", "-id"]
        permissions = [("yukleme_onayla", "Yüklemeyi onaylayabilir (stoktan düşer)")]

    def __str__(self):
        return f"{self.yukleme_no} - {self.arac}"

    def save(self, *args, **kwargs):
        if not self.sofor and self.arac_id:
            self.sofor = self.arac.sofor
        super().save(*args, **kwargs)
        if not self.yukleme_no:
            self.yukleme_no = f"YK{self.tarih:%y}-{self.pk:05d}"
            super().save(update_fields=["yukleme_no"])

    def get_absolute_url(self):
        return reverse("sevkiyat:yukleme_detay", args=[self.pk])

    @property
    def toplam_palet(self):
        return sum(s.palet_sayisi or 0 for s in self.satirlar.all())


class YuklemeSatiri(models.Model):
    yukleme = models.ForeignKey(Yukleme, on_delete=models.CASCADE, related_name="satirlar")
    malzeme = models.ForeignKey(Malzeme, verbose_name="Ürün", on_delete=models.PROTECT)
    miktar = models.DecimalField("Miktar", **MIKTAR_ALANI)
    birim = models.ForeignKey(Birim, verbose_name="Birim", on_delete=models.PROTECT)
    ana_miktar = models.DecimalField("Miktar (ana birim)", editable=False, **MIKTAR_ALANI)
    parti = models.ForeignKey(
        Parti, verbose_name="Parti", null=True, blank=True, on_delete=models.PROTECT,
        help_text="Boşsa FEFO (SKT'si en yakın parti önce) ile otomatik seçilir.",
    )
    palet_sayisi = models.PositiveIntegerField("Palet", null=True, blank=True)
    hareketler = models.ManyToManyField(StokHareketi, blank=True, editable=False, related_name="+")

    class Meta:
        verbose_name = "Yükleme satırı"
        verbose_name_plural = "Yükleme satırları"
        constraints = [
            models.CheckConstraint(condition=models.Q(miktar__gt=0), name="yukleme_miktar_pozitif")
        ]

    def __str__(self):
        return f"{self.yukleme.yukleme_no} / {self.malzeme.kod}"

    @property
    def partiler_metni(self):
        partiler = []
        for h in self.hareketler.all():
            if h.parti and h.tip == StokHareketi.Tip.CIKIS:
                partiler.append(f"{h.parti.parti_no} ({sayi(h.miktar)})")
        return ", ".join(partiler)

