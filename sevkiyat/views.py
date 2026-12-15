import csv
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from stok.services import sade_miktar
from stok.views import Yetki

from . import services
from .forms import AracForm, YuklemeForm, YuklemeSatiriFormSet
from .models import Arac, Yukleme, YuklemeSatiri

Durum = Yukleme.Durum


def _tarih(deger, varsayilan):
    try:
        return date.fromisoformat(deger) if deger else varsayilan
    except ValueError:
        return varsayilan


# --- Araçlar ----------------------------------------------------------------


class AracListe(Yetki, ListView):
    permission_required = "sevkiyat.view_arac"
    model = Arac
    template_name = "sevkiyat/arac_liste.html"

    def get_queryset(self):
        bugun = timezone.localdate()
        return Arac.objects.annotate(
            bugun_yukleme=Count(
                "yuklemeler", filter=Q(yuklemeler__tarih=bugun, yuklemeler__durum=Durum.YUKLENDI)
            ),
            toplam_yukleme=Count("yuklemeler", filter=Q(yuklemeler__durum=Durum.YUKLENDI)),
        )


def _arac_form(request, nesne=None):
    form = AracForm(request.POST or None, instance=nesne)
    if request.method == "POST" and form.is_valid():
        arac = form.save()
        messages.success(request, f"Araç {arac} kaydedildi.")
        return redirect("sevkiyat:arac_liste")
    return render(
        request, "stok/form.html",
        {"form": form, "baslik": f"Araç düzenle: {nesne}" if nesne else "Yeni araç"},
    )


@login_required
@permission_required("sevkiyat.add_arac", raise_exception=True)
def arac_ekle(request):
    return _arac_form(request)


@login_required
@permission_required("sevkiyat.change_arac", raise_exception=True)
def arac_duzenle(request, pk):
    return _arac_form(request, get_object_or_404(Arac, pk=pk))


# --- Yüklemeler -------------------------------------------------------------


class YuklemeListe(Yetki, ListView):
    permission_required = "sevkiyat.view_yukleme"
    model = Yukleme
    template_name = "sevkiyat/yukleme_liste.html"
    paginate_by = 50

    def get_queryset(self):
        qs = Yukleme.objects.select_related("arac", "kaynak_depo").annotate(
            kalem=Count("satirlar"), palet=Sum("satirlar__palet_sayisi")
        ).order_by("-tarih", "-id")
        g = self.request.GET
        if g.get("durum"):
            qs = qs.filter(durum=g["durum"])
        if g.get("arac"):
            qs = qs.filter(arac_id=g["arac"])
        if g.get("baslangic"):
            qs = qs.filter(tarih__gte=g["baslangic"])
        if g.get("bitis"):
            qs = qs.filter(tarih__lte=g["bitis"])
        if g.get("q"):
            q = g["q"].strip()
            urunlu = YuklemeSatiri.objects.filter(
                Q(malzeme__kod__icontains=q) | Q(malzeme__ad__icontains=q)
            ).values("yukleme_id")
            qs = qs.filter(
                Q(yukleme_no__icontains=q) | Q(irsaliye_no__icontains=q) | Q(musteri__icontains=q)
                | Q(arac__plaka__icontains=q) | Q(pk__in=urunlu)
            )
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["durumlar"] = Durum.choices
        ctx["araclar"] = Arac.objects.all()
        return ctx


class YuklemeDetay(Yetki, DetailView):
    permission_required = "sevkiyat.view_yukleme"
    model = Yukleme
    template_name = "sevkiyat/yukleme_detay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["satirlar"] = self.object.satirlar.select_related(
            "malzeme", "malzeme__birim", "birim", "parti"
        ).prefetch_related("hareketler__parti")
        ctx["yazdir"] = self.request.GET.get("yazdir") == "1"
        return ctx


def _yukleme_form(request, nesne=None):
    if nesne is not None and nesne.durum != Durum.TASLAK:
        messages.error(request, "Yalnızca taslak yüklemeler düzenlenebilir.")
        return redirect(nesne.get_absolute_url())
    initial = None
    if nesne is None:
        initial = {"tarih": _tarih(request.GET.get("tarih"), timezone.localdate()),
                   "arac": request.GET.get("arac")}
    form = YuklemeForm(request.POST or None, instance=nesne, initial=initial)
    formset = YuklemeSatiriFormSet(request.POST or None, instance=nesne or Yukleme())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        onayla = "onayla" in request.POST
        if onayla and not request.user.has_perm("sevkiyat.yukleme_onayla"):
            form.add_error(None, "Yüklemeyi onaylama yetkiniz yok; taslak olarak kaydedin.")
        else:
            try:
                with transaction.atomic():
                    y = form.save(commit=False)
                    if nesne is None:
                        y.olusturan = request.user
                    y.save()
                    formset.instance = y
                    for satir in formset.save(commit=False):
                        services.satir_hazirla(satir)
                        satir.save()
                    for silinen in formset.deleted_objects:
                        silinen.delete()
                    if onayla:
                        services.yukleme_onayla(y, request.user)
            except ValidationError as e:
                for msg in e.messages:
                    form.add_error(None, msg)
            else:
                if onayla:
                    messages.success(request, f"Yükleme {y.yukleme_no} onaylandı; ürünler stoktan düşüldü.")
                else:
                    messages.success(request, f"Yükleme {y.yukleme_no} taslak olarak kaydedildi.")
                return redirect(y.get_absolute_url())
    return render(
        request, "sevkiyat/yukleme_form.html",
        {"form": form, "formset": formset,
         "baslik": f"Yükleme düzenle: {nesne.yukleme_no}" if nesne else "Yeni araç yüklemesi"},
    )


@login_required
@permission_required("sevkiyat.add_yukleme", raise_exception=True)
def yukleme_ekle(request):
    return _yukleme_form(request)


@login_required
@permission_required("sevkiyat.change_yukleme", raise_exception=True)
def yukleme_duzenle(request, pk):
    return _yukleme_form(request, get_object_or_404(Yukleme, pk=pk))


@login_required
@require_POST
def yukleme_islem(request, pk, islem):
    yukleme = get_object_or_404(Yukleme, pk=pk)
    if islem == "onayla":
        izin, fonk, mesaj = "sevkiyat.yukleme_onayla", services.yukleme_onayla, "onaylandı; ürünler stoktan düşüldü"
    elif islem == "iptal":
        izin, fonk, mesaj = "sevkiyat.change_yukleme", services.yukleme_iptal, "iptal edildi"
        if yukleme.durum == Durum.YUKLENDI:
            izin = "sevkiyat.yukleme_onayla"  # stoğu geri alır
            mesaj += "; ürünler depoya geri girildi"
    else:
        raise Http404
    if not request.user.has_perm(izin):
        messages.error(request, "Bu işlem için yetkiniz yok.")
        return redirect(yukleme.get_absolute_url())
    try:
        if islem == "iptal":
            fonk(yukleme, request.user, request.POST.get("neden", "").strip())
        else:
            fonk(yukleme, request.user)
    except ValidationError as e:
        for m in e.messages:
            messages.error(request, m)
    else:
        messages.success(request, f"Yükleme {yukleme.yukleme_no} {mesaj}.")
    return redirect(yukleme.get_absolute_url())


# --- Raporlar ---------------------------------------------------------------


@login_required
@permission_required("sevkiyat.view_yukleme", raise_exception=True)
def gunluk_rapor(request):
    tarih = _tarih(request.GET.get("tarih"), timezone.localdate())
    taslaklar = request.GET.get("taslak") == "1"
    ctx = services.gunluk_rapor(tarih, sadece_yuklenen=not taslaklar)
    ctx.update(
        tarih=tarih,
        onceki=tarih - timedelta(days=1),
        sonraki=tarih + timedelta(days=1),
        bugun=timezone.localdate(),
        taslaklar=taslaklar,
    )
    return render(request, "sevkiyat/gunluk_rapor.html", ctx)


def _csv_yanit(ad):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{ad}"'
    response.write("﻿")
    return response, csv.writer(response, delimiter=";")


def _sayi(d):
    return f"{sade_miktar(d):f}".replace(".", ",")


@login_required
@permission_required("sevkiyat.view_yukleme", raise_exception=True)
def gunluk_rapor_csv(request):
    tarih = _tarih(request.GET.get("tarih"), timezone.localdate())
    response, w = _csv_yanit(f"yukleme_{tarih:%Y%m%d}.csv")
    w.writerow(["Tarih", "Yükleme no", "Plaka", "Şoför", "Müşteri / Varış", "İrsaliye", "Depo",
                "Ürün kodu", "Ürün adı", "Miktar", "Birim", "Ana birim miktar", "Ana birim", "Palet", "Partiler"])
    rapor = services.gunluk_rapor(tarih)
    for a in rapor["araclar"]:
        for y in a.yuklemeler:
            for s in y.satirlar.all():
                w.writerow([
                    f"{y.tarih:%d.%m.%Y}", y.yukleme_no, y.arac.plaka, y.sofor, y.musteri, y.irsaliye_no,
                    y.kaynak_depo.kod, s.malzeme.kod, s.malzeme.ad, _sayi(s.miktar), s.birim.kod,
                    _sayi(s.ana_miktar), s.malzeme.birim.kod, s.palet_sayisi or "", s.partiler_metni,
                ])
    return response


@login_required
@permission_required("sevkiyat.view_yukleme", raise_exception=True)
def donem_ozeti(request):
    bugun = timezone.localdate()
    bitis = _tarih(request.GET.get("bitis"), bugun)
    baslangic = _tarih(request.GET.get("baslangic"), bitis - timedelta(days=6))
    if baslangic > bitis:
        baslangic, bitis = bitis, baslangic
    if (bitis - baslangic).days > 366:
        baslangic = bitis - timedelta(days=366)
        messages.info(request, "Dönem en fazla 1 yıl olabilir; başlangıç tarihi ayarlandı.")
    ctx = services.donem_ozeti(baslangic, bitis)
    ctx.update(baslangic=baslangic, bitis=bitis)
    if request.GET.get("format") == "csv":
        response, w = _csv_yanit(f"yukleme_ozet_{baslangic:%Y%m%d}_{bitis:%Y%m%d}.csv")
        w.writerow(["Ürün kodu", "Ürün adı", "Toplam miktar", "Birim", "Palet", "Araç sayısı"])
        for u in ctx["urunler"]:
            w.writerow([u.kod, u.ad, _sayi(u.miktar), u.birim, u.palet or "", u.arac_sayisi])
        return response
    return render(request, "sevkiyat/donem_ozeti.html", ctx)
