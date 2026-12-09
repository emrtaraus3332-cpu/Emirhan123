from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import format_html, format_html_join
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from stok import services as stok_services
from stok.models import Malzeme
from stok.views import Yetki

from . import services
from .forms import (
    KabulSatiriFormSet,
    KaliteKontrolForm,
    MalKabulForm,
    SiparisForm,
    SiparisSatiriFormSet,
    TedarikciForm,
    TedarikciMalzemeFormSet,
)
from .models import KaliteKontrol, MalKabul, MalKabulSatiri, SatinAlmaSiparisi, Tedarikci

Durum = SatinAlmaSiparisi.Durum


def _hatalar(form, e: ValidationError):
    for msg in e.messages:
        form.add_error(None, msg)


# --- Tedarikçi --------------------------------------------------------------


class TedarikciListe(Yetki, ListView):
    permission_required = "hammadde.view_tedarikci"
    model = Tedarikci
    template_name = "hammadde/tedarikci_liste.html"

    def get_queryset(self):
        qs = Tedarikci.objects.annotate(
            malzeme_sayisi=Count("malzemeler", distinct=True),
            acik_siparis=Count(
                "siparisler",
                filter=Q(siparisler__durum__in=SatinAlmaSiparisi.ACIK_DURUMLAR),
                distinct=True,
            ),
        ).order_by("unvan")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(kod__icontains=q) | Q(unvan__icontains=q) | Q(vergi_no=q))
        return qs


class TedarikciDetay(Yetki, DetailView):
    permission_required = "hammadde.view_tedarikci"
    model = Tedarikci
    template_name = "hammadde/tedarikci_detay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["malzemeler"] = self.object.malzemeler.select_related("malzeme", "malzeme__birim")
        ctx["siparisler"] = self.object.siparisler.all()[:20]
        ctx["kabuller"] = self.object.mal_kabulleri.all()[:20]
        return ctx


def _tedarikci_form(request, nesne=None):
    form = TedarikciForm(request.POST or None, instance=nesne)
    formset = TedarikciMalzemeFormSet(request.POST or None, instance=nesne or Tedarikci())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            t = form.save()
            formset.instance = t
            formset.save()
        messages.success(request, f"{t} kaydedildi.")
        return redirect(t.get_absolute_url())
    return render(
        request,
        "hammadde/tedarikci_form.html",
        {"form": form, "formset": formset, "baslik": "Tedarikçi düzenle" if nesne else "Yeni tedarikçi"},
    )


@login_required
@permission_required("hammadde.add_tedarikci", raise_exception=True)
def tedarikci_ekle(request):
    return _tedarikci_form(request)


@login_required
@permission_required("hammadde.change_tedarikci", raise_exception=True)
def tedarikci_duzenle(request, pk):
    return _tedarikci_form(request, get_object_or_404(Tedarikci, pk=pk))


# --- Satın alma siparişi ----------------------------------------------------


class SiparisListe(Yetki, ListView):
    permission_required = "hammadde.view_satinalmasiparisi"
    model = SatinAlmaSiparisi
    template_name = "hammadde/siparis_liste.html"
    paginate_by = 50

    def get_queryset(self):
        qs = SatinAlmaSiparisi.objects.select_related("tedarikci").prefetch_related("satirlar")
        g = self.request.GET
        if g.get("durum") == "ACIK":
            qs = qs.filter(durum__in=SatinAlmaSiparisi.ACIK_DURUMLAR)
        elif g.get("durum"):
            qs = qs.filter(durum=g["durum"])
        if g.get("tedarikci"):
            qs = qs.filter(tedarikci_id=g["tedarikci"])
        if g.get("q"):
            qs = qs.filter(
                Q(siparis_no__icontains=g["q"]) | Q(satirlar__malzeme__kod__icontains=g["q"])
            ).distinct()
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["durumlar"] = Durum.choices
        ctx["tedarikciler"] = Tedarikci.objects.all()
        return ctx


class SiparisDetay(Yetki, DetailView):
    permission_required = "hammadde.view_satinalmasiparisi"
    model = SatinAlmaSiparisi
    template_name = "hammadde/siparis_detay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["satirlar"] = self.object.satirlar.select_related("malzeme", "malzeme__birim", "birim")
        ctx["kabuller"] = self.object.mal_kabulleri.all()
        return ctx


def _siparis_form(request, nesne=None):
    if nesne is not None and nesne.durum != Durum.TASLAK:
        messages.error(request, "Yalnızca taslak siparişler düzenlenebilir.")
        return redirect(nesne.get_absolute_url())
    initial = {"tedarikci": request.GET.get("tedarikci")} if nesne is None else None
    form = SiparisForm(request.POST or None, instance=nesne, initial=initial)
    formset = SiparisSatiriFormSet(request.POST or None, instance=nesne or SatinAlmaSiparisi())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        try:
            with transaction.atomic():
                sip = form.save(commit=False)
                if nesne is None:
                    sip.olusturan = request.user
                sip.save()
                formset.instance = sip
                satirlar = formset.save(commit=False)
                for satir in satirlar:
                    services.siparis_satiri_hazirla(satir)
                    satir.save()
                for silinen in formset.deleted_objects:
                    silinen.delete()
        except ValidationError as e:
            _hatalar(form, e)
        else:
            messages.success(request, f"Sipariş {sip.siparis_no} kaydedildi (taslak).")
            return redirect(sip.get_absolute_url())
    return render(
        request,
        "hammadde/siparis_form.html",
        {"form": form, "formset": formset,
         "baslik": f"Sipariş düzenle: {nesne.siparis_no}" if nesne else "Yeni satın alma siparişi"},
    )


@login_required
@permission_required("hammadde.add_satinalmasiparisi", raise_exception=True)
def siparis_ekle(request):
    return _siparis_form(request)


@login_required
@permission_required("hammadde.change_satinalmasiparisi", raise_exception=True)
def siparis_duzenle(request, pk):
    return _siparis_form(request, get_object_or_404(SatinAlmaSiparisi, pk=pk))


@login_required
@require_POST
def siparis_islem(request, pk, islem):
    siparis = get_object_or_404(SatinAlmaSiparisi, pk=pk)
    izinler = {
        "onayla": ("hammadde.siparis_onayla", services.siparis_onayla, "onaylandı"),
        "iptal": ("hammadde.change_satinalmasiparisi", services.siparis_iptal, "iptal edildi"),
        "kapat": ("hammadde.change_satinalmasiparisi", services.siparis_kapat, "kapatıldı"),
    }
    if islem not in izinler:
        raise Http404
    izin, fonk, mesaj = izinler[islem]
    if not request.user.has_perm(izin):
        messages.error(request, "Bu işlem için yetkiniz yok.")
        return redirect(siparis.get_absolute_url())
    try:
        if islem == "onayla":
            fonk(siparis, request.user)
        else:
            fonk(siparis)
    except ValidationError as e:
        for m in e.messages:
            messages.error(request, m)
    else:
        messages.success(request, f"Sipariş {siparis.siparis_no} {mesaj}.")
    return redirect(siparis.get_absolute_url())


# --- Mal kabul --------------------------------------------------------------


class MalKabulListe(Yetki, ListView):
    permission_required = "hammadde.view_malkabul"
    model = MalKabul
    template_name = "hammadde/malkabul_liste.html"
    paginate_by = 50

    def get_queryset(self):
        qs = MalKabul.objects.select_related("tedarikci", "siparis").annotate(
            satir_sayisi=Count("satirlar", distinct=True),
            bekleyen=Count(
                "satirlar",
                filter=Q(satirlar__kalite_durumu=MalKabulSatiri.KaliteDurumu.BEKLIYOR),
                distinct=True,
            ),
        ).order_by("-tarih", "-id")
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(
                Q(kabul_no__icontains=q) | Q(irsaliye_no__icontains=q) | Q(tedarikci__unvan__icontains=q)
                | Q(satirlar__parti__parti_no__icontains=q)
            ).distinct()
        return qs


class MalKabulDetay(Yetki, DetailView):
    permission_required = "hammadde.view_malkabul"
    model = MalKabul
    template_name = "hammadde/malkabul_detay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["satirlar"] = self.object.satirlar.select_related(
            "malzeme", "malzeme__birim", "birim", "parti", "hedef_depo", "kalite_kontrol"
        )
        return ctx


@login_required
@permission_required("hammadde.add_malkabul", raise_exception=True)
def malkabul_ekle(request):
    siparis = None
    if request.GET.get("siparis") or request.POST.get("siparis"):
        siparis = get_object_or_404(
            SatinAlmaSiparisi, pk=request.GET.get("siparis") or request.POST.get("siparis")
        )
        if siparis.durum not in SatinAlmaSiparisi.ACIK_DURUMLAR:
            messages.error(request, f"{siparis.siparis_no} onaylı/açık bir sipariş değil.")
            return redirect(siparis.get_absolute_url())

    initial = []
    if siparis is not None and request.method != "POST":
        for s in siparis.satirlar.select_related("malzeme"):
            if s.kalan <= 0:
                continue
            # Kalan miktar sipariş biriminde tam sayıya denk geliyorsa o birimle öner (örn. 30 KOLI)
            katsayi = s.ana_miktar / s.miktar
            if s.birim_id != s.malzeme.birim_id and s.kalan % katsayi == 0:
                miktar, birim = s.kalan / katsayi, s.birim_id
            else:
                miktar, birim = s.kalan, s.malzeme.birim_id
            initial.append({
                "siparis_satiri": s.pk, "malzeme": s.malzeme_id, "miktar": stok_services.sade_miktar(miktar),
                "birim": birim, "hedef_depo": s.malzeme.varsayilan_depo_id,
            })
    form = MalKabulForm(request.POST or None, siparis=siparis)
    formset = KabulSatiriFormSet(request.POST or None, siparis=siparis, initial=initial or None)
    if initial:
        formset.extra = 0

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        mk = form.save(commit=False)
        mk.siparis = siparis
        girdiler = [
            services.KabulSatiriGirdisi(
                malzeme=d["malzeme"], miktar=d["miktar"], birim=d.get("birim"),
                hedef_depo=d.get("hedef_depo"), siparis_satiri=d.get("siparis_satiri"),
                parti_no=d.get("parti_no", ""), uretim_tarihi=d.get("uretim_tarihi"), skt=d.get("skt"),
            )
            for d in formset.dolu_satirlar()
        ]
        try:
            services.mal_kabul_kaydet(mal_kabul=mk, satirlar=girdiler, kullanici=request.user)
        except ValidationError as e:
            mk.pk, mk.kabul_no = None, None
            _hatalar(form, e)
        else:
            bekleyen = mk.satirlar.filter(kalite_durumu=MalKabulSatiri.KaliteDurumu.BEKLIYOR).count()
            messages.success(
                request,
                f"Mal kabul {mk.kabul_no} kaydedildi."
                + (f" {bekleyen} satır kalite onayı için karantinada." if bekleyen else ""),
            )
            return redirect(mk.get_absolute_url())
    return render(
        request,
        "hammadde/malkabul_form.html",
        {"form": form, "formset": formset, "siparis": siparis,
         "baslik": f"Mal kabul — {siparis.siparis_no}" if siparis else "Mal kabul (siparişsiz)"},
    )


# --- Kalite kontrol ---------------------------------------------------------


@login_required
@permission_required("hammadde.view_malkabul", raise_exception=True)
def kalite_bekleyenler(request):
    satirlar = MalKabulSatiri.objects.filter(
        kalite_durumu=MalKabulSatiri.KaliteDurumu.BEKLIYOR
    ).select_related("mal_kabul", "mal_kabul__tedarikci", "malzeme", "malzeme__birim", "parti", "hedef_depo")
    return render(request, "hammadde/kalite_bekleyenler.html", {"satirlar": satirlar})


@login_required
@permission_required("hammadde.kalite_onay", raise_exception=True)
def kalite_kontrol(request, satir_pk):
    satir = get_object_or_404(
        MalKabulSatiri.objects.select_related("mal_kabul", "malzeme", "malzeme__birim", "parti", "hedef_depo"),
        pk=satir_pk,
    )
    if satir.kalite_durumu != MalKabulSatiri.KaliteDurumu.BEKLIYOR:
        messages.info(request, "Bu satırın kalite kontrolü yapılmış.")
        return redirect(satir.mal_kabul.get_absolute_url())
    form = KaliteKontrolForm(
        request.POST or None,
        initial={"kabul_miktar": satir.ana_miktar, "red_miktar": Decimal("0")},
    )
    if request.method == "POST" and form.is_valid():
        try:
            services.kalite_kontrol_kaydet(satir=satir, kontrol=form.save(commit=False), kullanici=request.user)
        except ValidationError as e:
            _hatalar(form, e)
        else:
            messages.success(request, f"Kalite kontrolü kaydedildi: {satir.malzeme.kod}")
            sonraki = MalKabulSatiri.objects.filter(
                mal_kabul=satir.mal_kabul, kalite_durumu=MalKabulSatiri.KaliteDurumu.BEKLIYOR
            ).first()
            if sonraki:
                return redirect("hammadde:kalite_kontrol", satir_pk=sonraki.pk)
            return redirect(satir.mal_kabul.get_absolute_url())
    return render(request, "hammadde/kalite_form.html", {"form": form, "satir": satir})


# --- İhtiyaç planı ----------------------------------------------------------


@login_required
@permission_required("hammadde.view_satinalmasiparisi", raise_exception=True)
def ihtiyac_plani(request):
    tumu = request.GET.get("tumu") == "1"
    plan = services.ihtiyac_plani(sadece_ihtiyac=not tumu)
    if request.method == "POST":
        if not request.user.has_perm("hammadde.add_satinalmasiparisi"):
            messages.error(request, "Sipariş oluşturma yetkiniz yok.")
            return redirect("hammadde:ihtiyac_plani")
        secilen = []
        for mid in request.POST.getlist("sec"):
            try:
                miktar = Decimal(request.POST.get(f"miktar_{mid}", "0").replace(",", "."))
            except InvalidOperation:
                continue
            m = Malzeme.objects.filter(pk=mid, aktif=True).first()
            if m and miktar > 0:
                secilen.append((m, miktar))
        if not secilen:
            messages.warning(request, "Sipariş için miktarı girilmiş malzeme seçmediniz.")
            return redirect(request.get_full_path())
        siparisler, atlananlar = services.onerilerden_siparis_olustur(secilen, request.user)
        if siparisler:
            linkler = format_html_join(
                ", ", '<a href="{}">{}</a>', ((s.get_absolute_url(), s.siparis_no) for s in siparisler)
            )
            messages.success(
                request,
                format_html("{} taslak sipariş oluşturuldu: {}. Kontrol edip onaylayın.", len(siparisler), linkler),
            )
        if atlananlar:
            messages.warning(
                request, "Tedarikçisi tanımlı olmadığı için atlandı: " + ", ".join(m.kod for m in atlananlar)
            )
        return redirect("hammadde:siparis_liste")
    return render(request, "hammadde/ihtiyac_plani.html", {"plan": plan, "tumu": tumu})
