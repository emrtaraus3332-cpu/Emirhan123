from django import forms
from django.utils import timezone

from .models import Depo, Malzeme, Parti, StokHareketi

Tip = StokHareketi.Tip


class BootstrapMixin:
    def _bootstrap(self):
        for field in self.fields.values():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")


class DepoForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Depo
        fields = ["kod", "ad", "tip", "sicaklik_min", "sicaklik_max", "adres", "aktif"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class MalzemeForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Malzeme
        fields = [
            "kod",
            "ad",
            "tip",
            "kategori",
            "birim",
            "barkod",
            "min_stok",
            "raf_omru_gun",
            "saklama_kosulu",
            "alerjen_bilgisi",
            "parti_takibi",
            "aktif",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class HareketForm(BootstrapMixin, forms.Form):
    """Hareket tipine göre alanları daraltılan tek form."""

    tarih = forms.DateTimeField(
        label="Tarih",
        initial=timezone.now,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )
    malzeme = forms.ModelChoiceField(
        label="Malzeme", queryset=Malzeme.objects.filter(aktif=True).select_related("birim")
    )
    kaynak_depo = forms.ModelChoiceField(
        label="Kaynak depo", queryset=Depo.objects.filter(aktif=True), required=False
    )
    hedef_depo = forms.ModelChoiceField(
        label="Hedef depo", queryset=Depo.objects.filter(aktif=True), required=False
    )
    # Çıkış/transfer/fire için mevcut parti seçimi
    parti = forms.ModelChoiceField(
        label="Parti (FEFO sıralı)", queryset=Parti.objects.all(), required=False
    )
    # Giriş için parti bilgileri
    parti_no = forms.CharField(label="Parti / Lot no", max_length=50, required=False)
    uretim_tarihi = forms.DateField(
        label="Üretim tarihi", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    skt = forms.DateField(
        label="SKT / TETT",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Boş bırakılırsa raf ömründen hesaplanır.",
    )
    tedarikci = forms.CharField(label="Tedarikçi", max_length=150, required=False)
    miktar = forms.DecimalField(label="Miktar", max_digits=14, decimal_places=3, min_value=0.001)
    belge_no = forms.CharField(label="Belge no", max_length=50, required=False)
    aciklama = forms.CharField(label="Açıklama", max_length=255, required=False)

    GIRIS_ALANLARI = {"parti_no", "uretim_tarihi", "skt", "tedarikci"}

    def __init__(self, *args, tip, **kwargs):
        super().__init__(*args, **kwargs)
        self.tip = tip
        if tip not in StokHareketi.KAYNAK_GEREKLI:
            del self.fields["kaynak_depo"]
        else:
            self.fields["kaynak_depo"].required = True
        if tip not in StokHareketi.HEDEF_GEREKLI:
            del self.fields["hedef_depo"]
        else:
            self.fields["hedef_depo"].required = True
        if tip == Tip.GIRIS:
            del self.fields["parti"]
        else:
            for alan in self.GIRIS_ALANLARI:
                del self.fields[alan]
        self._bootstrap()

    def clean(self):
        data = super().clean()
        malzeme = data.get("malzeme")
        if malzeme and malzeme.parti_takibi:
            if self.tip == Tip.GIRIS and not data.get("parti_no"):
                self.add_error("parti_no", "Bu malzeme parti takipli; parti no zorunludur.")
            if self.tip != Tip.GIRIS and not data.get("parti"):
                self.add_error("parti", "Bu malzeme parti takipli; parti seçiniz.")
        parti = data.get("parti")
        if parti and malzeme and parti.malzeme_id != malzeme.pk:
            self.add_error("parti", "Seçilen parti bu malzemeye ait değil.")
        u, s = data.get("uretim_tarihi"), data.get("skt")
        if u and s and s < u:
            self.add_error("skt", "SKT üretim tarihinden önce olamaz.")
        k, h = data.get("kaynak_depo"), data.get("hedef_depo")
        if k and h and k == h:
            self.add_error("hedef_depo", "Kaynak ve hedef depo aynı olamaz.")
        return data


class SayimForm(BootstrapMixin, forms.Form):
    depo = forms.ModelChoiceField(label="Depo", queryset=Depo.objects.filter(aktif=True))
    malzeme = forms.ModelChoiceField(
        label="Malzeme", queryset=Malzeme.objects.filter(aktif=True).select_related("birim")
    )
    parti = forms.ModelChoiceField(label="Parti", queryset=Parti.objects.all(), required=False)
    sayilan_miktar = forms.DecimalField(
        label="Sayılan miktar", max_digits=14, decimal_places=3, min_value=0
    )
    aciklama = forms.CharField(label="Açıklama", max_length=255, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean(self):
        data = super().clean()
        malzeme, parti = data.get("malzeme"), data.get("parti")
        if malzeme and malzeme.parti_takibi and not parti:
            self.add_error("parti", "Bu malzeme parti takipli; parti seçiniz.")
        if malzeme and parti and parti.malzeme_id != malzeme.pk:
            self.add_error("parti", "Seçilen parti bu malzemeye ait değil.")
        return data
