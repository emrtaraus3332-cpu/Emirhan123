from django import forms
from django.utils import timezone

from stok.forms import BirimSecimMixin, BootstrapMixin
from stok.models import Birim, Depo, Malzeme

from .models import (
    KaliteKontrol,
    MalKabul,
    SatinAlmaSiparisi,
    SiparisSatiri,
    Tedarikci,
    TedarikciMalzeme,
)

TARIH = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
TARIH_SAAT = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


def _aktif_malzemeler():
    return Malzeme.objects.filter(aktif=True).select_related("birim")


class BootstrapModelForm(BootstrapMixin, forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._bootstrap()


class TedarikciForm(BootstrapModelForm):
    class Meta:
        model = Tedarikci
        fields = [
            "kod", "unvan", "vergi_dairesi", "vergi_no", "yetkili_kisi", "telefon", "eposta",
            "adres", "onayli", "sertifikalar", "son_denetim", "notlar", "aktif",
        ]
        widgets = {"son_denetim": TARIH, "adres": forms.Textarea(attrs={"rows": 2}),
                   "notlar": forms.Textarea(attrs={"rows": 2})}


class TedarikciMalzemeForm(BootstrapModelForm):
    class Meta:
        model = TedarikciMalzeme
        fields = ["malzeme", "tedarikci_kodu", "tedarik_suresi_gun", "son_fiyat", "tercihli"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["malzeme"].queryset = _aktif_malzemeler()


TedarikciMalzemeFormSet = forms.inlineformset_factory(
    Tedarikci, TedarikciMalzeme, form=TedarikciMalzemeForm, extra=3, can_delete=True
)


class SiparisForm(BootstrapModelForm):
    class Meta:
        model = SatinAlmaSiparisi
        fields = ["tedarikci", "siparis_tarihi", "teslim_tarihi", "aciklama"]
        widgets = {"siparis_tarihi": TARIH, "teslim_tarihi": TARIH,
                   "aciklama": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tedarikci"].queryset = Tedarikci.objects.filter(aktif=True)
        self.fields["tedarikci"].help_text = "Yalnızca onaylı tedarikçilerin siparişi onaylanabilir."

    def clean(self):
        d = super().clean()
        s, t = d.get("siparis_tarihi"), d.get("teslim_tarihi")
        if s and t and t < s:
            self.add_error("teslim_tarihi", "Teslim tarihi sipariş tarihinden önce olamaz.")
        return d


class SiparisSatiriForm(BirimSecimMixin, BootstrapModelForm):
    class Meta:
        model = SiparisSatiri
        fields = ["malzeme", "miktar", "birim", "birim_fiyat"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["malzeme"].queryset = _aktif_malzemeler()
        self.fields["birim"].required = False
        self.fields["birim"].help_text = ""

    def clean(self):
        d = super().clean()
        if d.get("malzeme") and not d.get("birim"):
            d["birim"] = d["malzeme"].birim
            self.instance.birim = d["birim"]
        self._birim_dogrula(d)
        return d


SiparisSatiriFormSet = forms.inlineformset_factory(
    SatinAlmaSiparisi, SiparisSatiri, form=SiparisSatiriForm, extra=3, can_delete=True,
    min_num=1, validate_min=True,
)


class MalKabulForm(BootstrapModelForm):
    class Meta:
        model = MalKabul
        fields = [
            "tedarikci", "tarih", "irsaliye_no", "arac_plaka", "arac_sicaklik",
            "karantina_depo", "aciklama",
        ]
        widgets = {"tarih": TARIH_SAAT, "aciklama": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, siparis=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.siparis = siparis
        self.fields["tedarikci"].queryset = Tedarikci.objects.filter(aktif=True)
        self.fields["tarih"].initial = timezone.now
        kar = Depo.objects.filter(aktif=True, tip=Depo.Tip.KARANTINA)
        self.fields["karantina_depo"].queryset = kar
        if kar.count() == 1:
            self.fields["karantina_depo"].initial = kar.first()
        if siparis is not None:
            self.fields["tedarikci"].initial = siparis.tedarikci
            self.fields["tedarikci"].disabled = True

    def clean_tedarikci(self):
        if self.siparis is not None:
            return self.siparis.tedarikci
        return self.cleaned_data["tedarikci"]


class KabulSatiriForm(BirimSecimMixin, BootstrapMixin, forms.Form):
    siparis_satiri = forms.ModelChoiceField(
        queryset=SiparisSatiri.objects.none(), required=False, widget=forms.HiddenInput
    )
    malzeme = forms.ModelChoiceField(label="Malzeme", queryset=Malzeme.objects.none())
    miktar = forms.DecimalField(label="Miktar", max_digits=14, decimal_places=3, min_value=0.001)
    birim = forms.ModelChoiceField(label="Birim", queryset=Birim.objects.all(), required=False)
    parti_no = forms.CharField(label="Tedarikçi lot no", max_length=50, required=False)
    uretim_tarihi = forms.DateField(label="Üretim tarihi", required=False, widget=TARIH)
    skt = forms.DateField(label="SKT / TETT", required=False, widget=TARIH)
    hedef_depo = forms.ModelChoiceField(
        label="Hedef depo", queryset=Depo.objects.none(), required=False
    )

    def __init__(self, *args, siparis=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["malzeme"].queryset = _aktif_malzemeler()
        self.fields["hedef_depo"].queryset = Depo.objects.filter(aktif=True).exclude(
            tip=Depo.Tip.KARANTINA
        )
        if siparis is not None:
            self.fields["siparis_satiri"].queryset = siparis.satirlar.all()
        self._bootstrap()

    def clean(self):
        d = super().clean()
        m = d.get("malzeme")
        if m and m.parti_takibi and not d.get("parti_no"):
            self.add_error("parti_no", "Parti takipli malzemede lot no zorunlu.")
        if m and not d.get("hedef_depo") and not m.varsayilan_depo_id:
            self.add_error("hedef_depo", "Varsayılan depo yok; hedef depo seçiniz.")
        u, s = d.get("uretim_tarihi"), d.get("skt")
        if u and s and s < u:
            self.add_error("skt", "SKT üretim tarihinden önce olamaz.")
        ss = d.get("siparis_satiri")
        if ss and m and ss.malzeme_id != m.pk:
            self.add_error("malzeme", "Sipariş satırındaki malzeme ile aynı olmalı.")
        self._birim_dogrula(d)
        return d


class BaseKabulSatiriFormSet(forms.BaseFormSet):
    def __init__(self, *args, siparis=None, **kwargs):
        self.siparis = siparis
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        kw = super().get_form_kwargs(index)
        kw["siparis"] = self.siparis
        return kw

    def dolu_satirlar(self):
        return [f.cleaned_data for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")]

    def clean(self):
        if any(self.errors):
            return
        if not self.dolu_satirlar():
            raise forms.ValidationError("En az bir satır girilmelidir.")


KabulSatiriFormSet = forms.formset_factory(
    KabulSatiriForm, formset=BaseKabulSatiriFormSet, extra=3, can_delete=True
)


class KaliteKontrolForm(BootstrapModelForm):
    class Meta:
        model = KaliteKontrol
        fields = [
            "ambalaj_uygun", "etiket_uygun", "sicaklik_uygun", "duyusal_uygun", "belge_uygun",
            "olculen_sicaklik", "kabul_miktar", "red_miktar", "red_islemi", "red_nedeni", "notlar",
        ]
        widgets = {"notlar": forms.Textarea(attrs={"rows": 2})}
