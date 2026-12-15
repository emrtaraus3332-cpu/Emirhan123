from django import forms
from django.utils import timezone

from .models import Birim, Depo, Malzeme, MalzemeBirimi, Parti, StokHareketi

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
            "hedef_stok",
            "raf_omru_gun",
            "saklama_kosulu",
            "alerjen_bilgisi",
            "parti_takibi",
            "giris_kontrolu",
            "varsayilan_depo",
            "aktif",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["varsayilan_depo"].queryset = Depo.objects.filter(aktif=True)
        self._bootstrap()


class MalzemeBirimiForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = MalzemeBirimi
        fields = ["birim", "katsayi"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class BaseMalzemeBirimiFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        ana = self.instance.birim_id if self.instance else None
        gorulen = set()
        for f in self.forms:
            if not hasattr(f, "cleaned_data") or f.cleaned_data.get("DELETE"):
                continue
            birim = f.cleaned_data.get("birim")
            if not birim:
                continue
            if birim.pk == ana:
                f.add_error("birim", "Ana birim dönüşüm olarak eklenemez.")
            if birim.pk in gorulen:
                f.add_error("birim", "Aynı birim iki kez eklenemez.")
            gorulen.add(birim.pk)


MalzemeBirimiFormSet = forms.inlineformset_factory(
    Malzeme,
    MalzemeBirimi,
    form=MalzemeBirimiForm,
    formset=BaseMalzemeBirimiFormSet,
    extra=2,
    can_delete=True,
)


class BirimSecimMixin:
    """Malzemeye tanımlı birimlerden birinin seçilmesini doğrular."""

    def _birim_dogrula(self, data):
        malzeme, birim = data.get("malzeme"), data.get("birim")
        if malzeme and birim and birim.pk != malzeme.birim_id:
            if not malzeme.birimler.filter(birim=birim).exists():
                self.add_error("birim", f"{malzeme.kod} için {birim} birimi tanımlı değil.")


class HareketForm(BirimSecimMixin, BootstrapMixin, forms.Form):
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
    birim = forms.ModelChoiceField(
        label="Birim",
        queryset=Birim.objects.all(),
        required=False,
        help_text="Boşsa malzemenin ana birimi kullanılır.",
    )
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
        self._birim_dogrula(data)
        return data


class SayimForm(BirimSecimMixin, BootstrapMixin, forms.Form):
    depo = forms.ModelChoiceField(label="Depo", queryset=Depo.objects.filter(aktif=True))
    malzeme = forms.ModelChoiceField(
        label="Malzeme", queryset=Malzeme.objects.filter(aktif=True).select_related("birim")
    )
    parti = forms.ModelChoiceField(label="Parti", queryset=Parti.objects.all(), required=False)
    sayilan_miktar = forms.DecimalField(
        label="Sayılan miktar", max_digits=14, decimal_places=3, min_value=0
    )
    birim = forms.ModelChoiceField(
        label="Birim",
        queryset=Birim.objects.all(),
        required=False,
        help_text="Boşsa malzemenin ana birimi kullanılır.",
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
        self._birim_dogrula(data)
        return data


class ExcelAktarimForm(BootstrapMixin, forms.Form):
    dosya = forms.FileField(
        label="Excel dosyası (.xlsx)",
        help_text="Sütunlar: STOK_KODU, STOK_ADI, MIKTAR, BIRIM",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean_dosya(self):
        f = self.cleaned_data["dosya"]
        if not f.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("Yalnızca .xlsx dosyaları desteklenir.")
        if f.size > 10 * 1024 * 1024:
            raise forms.ValidationError("Dosya 10 MB'tan büyük olamaz.")
        return f


class ExcelOnayForm(BootstrapMixin, forms.Form):
    stok_aktar = forms.BooleanField(
        label="Miktarları stok olarak aktar", required=False, initial=True,
        help_text="Seçilen depodaki stok Excel'deki miktara getirilir (tekrar aktarımda çift giriş olmaz).",
    )
    depo = forms.ModelChoiceField(
        label="Depo", queryset=Depo.objects.filter(aktif=True), required=False,
        help_text="Yeni kartların varsayılan deposu da bu olur.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()

    def clean(self):
        d = super().clean()
        if d.get("stok_aktar") and not d.get("depo"):
            self.add_error("depo", "Stok aktarmak için depo seçiniz.")
        return d


class UrunKayitForm(BootstrapMixin, forms.ModelForm):
    """Tek ekranda yeni ürün kartı + (isteğe bağlı) ilk stok girişi."""

    giris_miktar = forms.DecimalField(
        label="Stoğa giriş miktarı", max_digits=14, decimal_places=3, min_value=0, required=False,
        help_text="Boş bırakılırsa yalnızca ürün kartı açılır.",
    )
    giris_depo = forms.ModelChoiceField(
        label="Giriş deposu", queryset=Depo.objects.filter(aktif=True), required=False
    )
    parti_no = forms.CharField(label="Parti / Lot no", max_length=50, required=False)
    uretim_tarihi = forms.DateField(
        label="Üretim tarihi", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    skt = forms.DateField(
        label="SKT / TETT", required=False, widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Boşsa üretim tarihi + raf ömründen hesaplanır.",
    )
    belge_no = forms.CharField(label="Belge no", max_length=50, required=False)

    class Meta:
        model = Malzeme
        fields = [
            "kod", "ad", "tip", "birim", "kategori", "barkod", "min_stok",
            "raf_omru_gun", "parti_takibi", "giris_kontrolu",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parti_takibi"].initial = False
        self.fields["giris_kontrolu"].initial = False
        self._bootstrap()

    def clean(self):
        d = super().clean()
        miktar = d.get("giris_miktar")
        if miktar:
            if not d.get("giris_depo"):
                self.add_error("giris_depo", "Stok girişi için depo seçiniz.")
            if d.get("parti_takibi") and not d.get("parti_no"):
                self.add_error("parti_no", "Parti takipli ürün için parti no zorunludur.")
        u, s = d.get("uretim_tarihi"), d.get("skt")
        if u and s and s < u:
            self.add_error("skt", "SKT üretim tarihinden önce olamaz.")
        return d
