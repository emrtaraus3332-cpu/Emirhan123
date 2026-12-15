import csv
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from . import ice_aktarma, services
from .forms import (
    DepoForm,
    ExcelAktarimForm,
    ExcelOnayForm,
    HareketForm,
    MalzemeBirimiFormSet,
    MalzemeForm,
    SayimForm,
    UrunKayitForm,
)
from .models import Depo, Malzeme, Parti, StokBakiye, StokHareketi

Tip = StokHareketi.Tip


class Yetki(LoginRequiredMixin, PermissionRequiredMixin):
    raise_exception = True


# --- Depo -------------------------------------------------------------------


class DepoListe(Yetki, ListView):
    permission_required = "stok.view_depo"
    model = Depo
    template_name = "stok/depo_liste.html"

    def get_queryset(self):
        return Depo.objects.annotate(
            kalem_sayisi=Count(
                "bakiyeler__malzeme", filter=Q(bakiyeler__miktar__gt=0), distinct=True
            )
        )


class DepoEkle(Yetki, CreateView):
    permission_required = "stok.add_depo"
    model = Depo
    form_class = DepoForm
    template_name = "stok/form.html"
    success_url = reverse_lazy("stok:depo_liste")
    extra_context = {"baslik": "Yeni depo"}


class DepoDuzenle(Yetki, UpdateView):
    permission_required = "stok.change_depo"
    model = Depo
    form_class = DepoForm
    template_name = "stok/form.html"
    success_url = reverse_lazy("stok:depo_liste")
    extra_context = {"baslik": "Depo düzenle"}


# --- Malzeme ----------------------------------------------------------------


class MalzemeListe(Yetki, ListView):
    permission_required = "stok.view_malzeme"
    model = Malzeme
    template_name = "stok/malzeme_liste.html"
    paginate_by = 50

    def get_queryset(self):
        qs = Malzeme.objects.select_related("birim", "kategori").annotate(
            toplam=Sum("bakiyeler__miktar")
        ).order_by("kod")
        q = self.request.GET.get("q", "").strip()
        tip = self.request.GET.get("tip", "")
        if q:
            qs = qs.filter(Q(kod__icontains=q) | Q(ad__icontains=q) | Q(barkod=q))
        if tip:
            qs = qs.filter(tip=tip)
        if self.request.GET.get("pasif") != "1":
            qs = qs.filter(aktif=True)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["tipler"] = Malzeme.Tip.choices
        return ctx


class MalzemeFormMixin:
    """Malzeme kartı + alternatif birim dönüşümleri (koli, adet...) birlikte kaydedilir."""

    model = Malzeme
    form_class = MalzemeForm
    template_name = "stok/malzeme_form.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if "birim_formset" not in ctx:
            ctx["birim_formset"] = MalzemeBirimiFormSet(instance=self.object or Malzeme())
        return ctx

    def form_valid(self, form):
        formset = MalzemeBirimiFormSet(self.request.POST, instance=form.instance)
        # Formset doğrulaması ana birimi bilmeli; henüz kaydedilmemiş olsa da form.instance'ta var.
        if not formset.is_valid():
            return self.render_to_response(self.get_context_data(form=form, birim_formset=formset))
        with transaction.atomic():
            self.object = form.save()
            formset.instance = self.object
            formset.save()
        messages.success(self.request, f"{self.object} kaydedildi.")
        return redirect(self.object.get_absolute_url())

    def form_invalid(self, form):
        formset = MalzemeBirimiFormSet(self.request.POST, instance=form.instance)
        return self.render_to_response(self.get_context_data(form=form, birim_formset=formset))


class MalzemeEkle(Yetki, MalzemeFormMixin, CreateView):
    permission_required = "stok.add_malzeme"
    extra_context = {"baslik": "Yeni malzeme"}


class MalzemeDuzenle(Yetki, MalzemeFormMixin, UpdateView):
    permission_required = "stok.change_malzeme"
    extra_context = {"baslik": "Malzeme düzenle"}


class MalzemeDetay(Yetki, DetailView):
    permission_required = "stok.view_malzeme"
    model = Malzeme
    template_name = "stok/malzeme_detay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        m = self.object
        ctx["bakiyeler"] = (
            m.bakiyeler.filter(miktar__gt=0)
            .select_related("parti", "depo")
            .order_by("depo__kod", "parti__skt")
        )
        ctx["hareketler"] = m.hareketler.select_related(
            "parti", "kaynak_depo", "hedef_depo", "kullanici"
        )[:100]
        return ctx


# --- Ürün kaydı (kart + ilk stok girişi) ------------------------------------


@login_required
@permission_required("stok.add_malzeme", raise_exception=True)
def urun_kayit(request):
    form = UrunKayitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        miktar = d.get("giris_miktar")
        if miktar and not request.user.has_perm("stok.add_stokhareketi"):
            form.add_error("giris_miktar", "Stok girişi yapma yetkiniz yok.")
        else:
            try:
                with transaction.atomic():
                    malzeme = form.save(commit=False)
                    malzeme.varsayilan_depo = d.get("giris_depo")
                    malzeme.save()
                    if miktar:
                        parti = None
                        if malzeme.parti_takibi:
                            parti = services.parti_bul_veya_olustur(
                                malzeme=malzeme, parti_no=d["parti_no"],
                                uretim_tarihi=d.get("uretim_tarihi"), skt=d.get("skt"),
                            )
                        services.hareket_kaydet(
                            tip=Tip.GIRIS, malzeme=malzeme, parti=parti,
                            hedef_depo=d["giris_depo"], miktar=miktar,
                            belge_no=d.get("belge_no", ""), aciklama="Ürün kaydı ile ilk giriş",
                            kullanici=request.user,
                        )
            except ValidationError as e:
                for msg in e.messages:
                    form.add_error(None, msg)
            else:
                ek = f", {services.sade_miktar(miktar)} {malzeme.birim} stoğa girildi" if miktar else ""
                messages.success(request, f"{malzeme} kaydedildi{ek}.")
                if "devam" in request.POST:
                    return redirect("stok:urun_kayit")
                return redirect(malzeme.get_absolute_url())
    return render(request, "stok/urun_kayit.html", {"form": form})


# --- Excel'den aktarım ------------------------------------------------------

AKTARIM_OTURUM = "excel_aktarim"


@login_required
@permission_required("stok.add_malzeme", raise_exception=True)
def excel_aktar(request):
    if request.method == "POST" and "onayla" in request.POST:
        veri = request.session.get(AKTARIM_OTURUM)
        if not veri:
            messages.error(request, "Önizleme süresi doldu; dosyayı tekrar yükleyin.")
            return redirect("stok:excel_aktar")
        satirlar = ice_aktarma.satirlari_yukle(veri["satirlar"])
        onay = ExcelOnayForm(request.POST)
        if onay.is_valid():
            d = onay.cleaned_data
            if d["stok_aktar"] and not request.user.has_perm("stok.add_stokhareketi"):
                onay.add_error("stok_aktar", "Stok girişi yapma yetkiniz yok.")
            else:
                try:
                    sonuc = ice_aktarma.ice_aktar(
                        satirlar, depo=d.get("depo"), stok_aktar=d["stok_aktar"],
                        kullanici=request.user,
                    )
                except ValidationError as e:
                    for msg in e.messages:
                        onay.add_error(None, msg)
                else:
                    del request.session[AKTARIM_OTURUM]
                    messages.success(
                        request,
                        f"Aktarım tamamlandı: {sonuc.yeni} yeni ürün, {sonuc.guncellenen} ad güncellendi, "
                        f"{sonuc.stok_giris} açılış girişi, {sonuc.stok_duzeltme} stok düzeltmesi, "
                        f"{sonuc.degismeyen_stok} stok zaten güncel.",
                    )
                    for h in sonuc.hatalar[:20]:
                        messages.warning(request, h)
                    if len(sonuc.hatalar) > 20:
                        messages.warning(request, f"... ve {len(sonuc.hatalar) - 20} uyarı daha.")
                    return redirect("stok:malzeme_liste")
        return render(request, "stok/excel_aktar.html", _onizleme_ctx(satirlar, veri["dosya"], onay))

    form = ExcelAktarimForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            satirlar = ice_aktarma.excel_oku(form.cleaned_data["dosya"])
        except ValidationError as e:
            for msg in e.messages:
                form.add_error("dosya", msg)
        else:
            if not satirlar:
                form.add_error("dosya", "Dosyada aktarılacak satır bulunamadı.")
            else:
                dosya_adi = form.cleaned_data["dosya"].name
                request.session[AKTARIM_OTURUM] = {
                    "dosya": dosya_adi, "satirlar": ice_aktarma.satirlari_sakla(satirlar)
                }
                return render(
                    request, "stok/excel_aktar.html",
                    _onizleme_ctx(satirlar, dosya_adi, ExcelOnayForm()),
                )
    return render(request, "stok/excel_aktar.html", {"form": form})


def _onizleme_ctx(satirlar, dosya_adi, onay):
    tip_adlari = dict(Malzeme.Tip.choices)
    for s in satirlar:
        s.tip_adi = tip_adlari.get(s.tip, s.tip)
        s.miktar_goster = s.miktar_dec
    return {
        "satirlar": satirlar,
        "dosya_adi": dosya_adi,
        "onay": onay,
        "yeni": sum(s.durum == "YENI" for s in satirlar),
        "mevcut": sum(s.durum == "MEVCUT" for s in satirlar),
        "hatali": sum(s.durum == "HATA" for s in satirlar),
    }


# --- Hareketler -------------------------------------------------------------


class HareketListe(Yetki, ListView):
    permission_required = "stok.view_stokhareketi"
    model = StokHareketi
    template_name = "stok/hareket_liste.html"
    paginate_by = 50

    def get_queryset(self):
        qs = StokHareketi.objects.select_related(
            "malzeme", "malzeme__birim", "parti", "kaynak_depo", "hedef_depo", "kullanici"
        )
        g = self.request.GET
        if g.get("tip"):
            qs = qs.filter(tip=g["tip"])
        if g.get("depo"):
            qs = qs.filter(Q(kaynak_depo_id=g["depo"]) | Q(hedef_depo_id=g["depo"]))
        if g.get("q"):
            q = g["q"].strip()
            qs = qs.filter(
                Q(malzeme__kod__icontains=q)
                | Q(malzeme__ad__icontains=q)
                | Q(parti__parti_no__icontains=q)
                | Q(belge_no__icontains=q)
            )
        if g.get("baslangic"):
            qs = qs.filter(tarih__date__gte=g["baslangic"])
        if g.get("bitis"):
            qs = qs.filter(tarih__date__lte=g["bitis"])
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["tipler"] = Tip.choices
        ctx["depolar"] = Depo.objects.all()
        return ctx


@login_required
@permission_required("stok.add_stokhareketi", raise_exception=True)
def hareket_ekle(request, tip):
    if tip not in Tip.values:
        raise Http404
    tip = Tip(tip)
    if tip in (Tip.SAYIM_FAZLA, Tip.SAYIM_EKSIK):
        return redirect("stok:sayim")

    form = HareketForm(request.POST or None, tip=tip)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        malzeme = d["malzeme"]
        try:
            parti = d.get("parti")
            if tip == Tip.GIRIS and malzeme.parti_takibi:
                parti = services.parti_bul_veya_olustur(
                    malzeme=malzeme,
                    parti_no=d["parti_no"],
                    uretim_tarihi=d.get("uretim_tarihi"),
                    skt=d.get("skt"),
                    tedarikci=d.get("tedarikci", ""),
                )
            hareket = services.hareket_kaydet(
                tip=tip,
                malzeme=malzeme,
                miktar=services.ana_birime_cevir(malzeme, d["miktar"], d.get("birim")),
                kaynak_depo=d.get("kaynak_depo"),
                hedef_depo=d.get("hedef_depo"),
                parti=parti,
                tarih=d["tarih"],
                belge_no=d.get("belge_no", ""),
                aciklama=d.get("aciklama", ""),
                kullanici=request.user,
            )
        except ValidationError as e:
            for msg in e.messages:
                form.add_error(None, msg)
        else:
            messages.success(
                request,
                f"{hareket.get_tip_display()} kaydedildi: {malzeme.kod} {malzeme.ad} — "
                f"{hareket.miktar.normalize():f} {malzeme.birim}",
            )
            if "devam" in request.POST:
                return redirect("stok:hareket_ekle", tip=tip.value)
            return redirect("stok:hareket_liste")

    return render(
        request,
        "stok/hareket_form.html",
        {"form": form, "tip": tip, "baslik": f"Yeni {tip.label.lower()}"},
    )


@login_required
@permission_required("stok.add_stokhareketi", raise_exception=True)
def sayim(request):
    form = SayimForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            hareket = services.sayim_kaydet(
                malzeme=d["malzeme"],
                depo=d["depo"],
                parti=d.get("parti"),
                sayilan_miktar=services.ana_birime_cevir(
                    d["malzeme"], d["sayilan_miktar"], d.get("birim")
                ),
                aciklama=d.get("aciklama", ""),
                kullanici=request.user,
            )
        except ValidationError as e:
            for msg in e.messages:
                form.add_error(None, msg)
        else:
            if hareket is None:
                messages.info(request, "Sayım sistemle uyumlu; düzeltme gerekmedi.")
            else:
                messages.success(request, f"Sayım farkı kaydedildi: {hareket}")
            return redirect("stok:sayim")
    return render(request, "stok/hareket_form.html", {"form": form, "baslik": "Stok sayımı"})


# --- Raporlar ---------------------------------------------------------------


def _bakiye_sorgusu(request):
    qs = (
        StokBakiye.objects.filter(miktar__gt=0)
        .select_related("malzeme", "malzeme__birim", "parti", "depo")
        .order_by("malzeme__kod", "depo__kod", "parti__skt")
    )
    g = request.GET
    if g.get("depo"):
        qs = qs.filter(depo_id=g["depo"])
    if g.get("tip"):
        qs = qs.filter(malzeme__tip=g["tip"])
    if g.get("q"):
        q = g["q"].strip()
        qs = qs.filter(
            Q(malzeme__kod__icontains=q)
            | Q(malzeme__ad__icontains=q)
            | Q(parti__parti_no__icontains=q)
        )
    return qs


@login_required
@permission_required("stok.view_stokbakiye", raise_exception=True)
def stok_durumu(request):
    qs = _bakiye_sorgusu(request)
    return render(
        request,
        "stok/stok_durumu.html",
        {
            "bakiyeler": qs,
            "depolar": Depo.objects.all(),
            "tipler": Malzeme.Tip.choices,
            "skt_uyari_gun": settings.STOK_SKT_UYARI_GUN,
        },
    )


@login_required
@permission_required("stok.view_stokbakiye", raise_exception=True)
def stok_durumu_csv(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="stok_durumu.csv"'
    response.write("﻿")  # Excel'in Türkçe karakterleri doğru açması için BOM
    w = csv.writer(response, delimiter=";")
    w.writerow(["Malzeme kodu", "Malzeme adı", "Tip", "Depo", "Parti", "SKT", "Miktar", "Birim"])
    for b in _bakiye_sorgusu(request):
        w.writerow(
            [
                b.malzeme.kod,
                b.malzeme.ad,
                b.malzeme.get_tip_display(),
                b.depo.kod,
                b.parti.parti_no if b.parti else "",
                b.parti.skt.strftime("%d.%m.%Y") if b.parti and b.parti.skt else "",
                str(b.miktar).replace(".", ","),
                b.malzeme.birim.kod,
            ]
        )
    return response


@login_required
@permission_required("stok.view_stokbakiye", raise_exception=True)
def skt_raporu(request):
    try:
        gun = int(request.GET.get("gun", settings.STOK_SKT_UYARI_GUN))
    except ValueError:
        gun = settings.STOK_SKT_UYARI_GUN
    return render(
        request,
        "stok/skt_raporu.html",
        {"bakiyeler": services.skt_yaklasanlar(gun), "gun": gun},
    )


@login_required
@permission_required("stok.view_stokbakiye", raise_exception=True)
def kritik_stok_raporu(request):
    return render(request, "stok/kritik_stok.html", {"kritikler": services.kritik_stoklar()})


# --- JSON uç noktaları (form yardımcıları) ---------------------------------


@login_required
@permission_required("stok.view_stokbakiye", raise_exception=True)
def api_partiler(request):
    """?malzeme=ID&depo=ID -> depodaki partiler (FEFO); &tum=1 -> malzemenin tüm partileri."""
    malzeme = get_object_or_404(Malzeme, pk=request.GET.get("malzeme") or 0)
    depo_id = request.GET.get("depo")
    sonuc = []
    if request.GET.get("tum") == "1" or not depo_id:
        for p in Parti.objects.filter(malzeme=malzeme).order_by("skt", "parti_no"):
            sonuc.append({"id": p.pk, "etiket": str(p), "miktar": None})
    else:
        depo = get_object_or_404(Depo, pk=depo_id)
        for b in services.fefo_partiler(malzeme, depo):
            if b.parti is None:
                continue
            sonuc.append(
                {
                    "id": b.parti.pk,
                    "etiket": f"{b.parti} — {b.miktar.normalize():f} {malzeme.birim}",
                    "miktar": str(b.miktar),
                }
            )
    depo_miktar = None
    if depo_id:
        depo_miktar = StokBakiye.objects.filter(malzeme=malzeme, depo_id=depo_id).aggregate(
            t=Sum("miktar")
        )["t"] or Decimal("0")
        depo_miktar = f"{services.sade_miktar(depo_miktar):f}"
    return JsonResponse(
        {
            "parti_takibi": malzeme.parti_takibi,
            "depo_miktar": depo_miktar,
            "birim": malzeme.birim.kod,
            "birimler": [
                {"id": b.pk, "kod": b.kod, "katsayi": f"{k.normalize():f}"}
                for b, k in services.kullanilabilir_birimler(malzeme)
            ],
            "partiler": sonuc,
        }
    )
