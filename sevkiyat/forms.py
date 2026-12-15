from django import forms

from stok.forms import BirimSecimMixin, BootstrapMixin
from stok.models import Depo, Malzeme, Parti

from .models import Arac, Yukleme, YuklemeSatiri


class BootstrapModelForm(BootstrapMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class AracForm(BootstrapModelForm):
    class Meta:
        model = Arac
        fields = ["plaka", "tip", "sofor", "telefon", "firma", "kapasite_palet", "kapasite_kg", "aktif"]


class YuklemeForm(BootstrapModelForm):
    class Meta:
        model = Yukleme
        fields = ["tarih", "arac", "sofor", "kaynak_depo", "musteri", "irsaliye_no", "aciklama"]
        widgets = {"tarih": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["arac"].queryset = Arac.objects.filter(aktif=True)
        self.fields["kaynak_depo"].queryset = Depo.objects.filter(aktif=True)


class YuklemeSatiriForm(BirimSecimMixin, BootstrapModelForm):
    class Meta:
        model = YuklemeSatiri
        fields = ["malzeme", "miktar", "birim", "parti", "palet_sayisi"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["malzeme"].queryset = Malzeme.objects.filter(aktif=True).select_related("birim")
        self.fields["malzeme"].widget.attrs["class"] = "form-select satir-malzeme"
        self.fields["birim"].required = False
        self.fields["birim"].widget.attrs["class"] = "form-select satir-birim"
        self.fields["parti"].required = False
        self.fields["parti"].empty_label = "Otomatik (FEFO)"
        self.fields["parti"].widget.attrs["class"] = "form-select satir-parti"
        # Seçili parti dışında listeyi JS doldurur; doğrulama için tüm partiler geçerli
        self.fields["parti"].queryset = Parti.objects.all()
        self.fields["miktar"].widget.attrs["step"] = "any"

    def clean(self):
        d = super().clean()
        m = d.get("malzeme")
        if m and not d.get("birim"):
            d["birim"] = m.birim
            self.instance.birim = m.birim
        if m and d.get("miktar") is not None and d["miktar"] <= 0:
            self.add_error("miktar", "Miktar sıfırdan büyük olmalı.")
        p = d.get("parti")
        if p and m and p.malzeme_id != m.pk:
            self.add_error("parti", "Parti bu ürüne ait değil.")
        if p and m and not m.parti_takibi:
            d["parti"] = None
            self.instance.parti = None
        self._birim_dogrula(d)
        return d


YuklemeSatiriFormSet = forms.inlineformset_factory(
    Yukleme, YuklemeSatiri, form=YuklemeSatiriForm, extra=3, can_delete=True,
    min_num=1, validate_min=True,
)
