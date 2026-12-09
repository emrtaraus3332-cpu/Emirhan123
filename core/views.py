from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from stok import services
from stok.models import Depo, Malzeme, StokHareketi


@login_required
def panel(request):
    ctx = {}
    if request.user.has_perm("stok.view_stokbakiye"):
        gun = settings.STOK_SKT_UYARI_GUN
        ctx.update(
            malzeme_sayisi=Malzeme.objects.filter(aktif=True).count(),
            depo_sayisi=Depo.objects.filter(aktif=True).count(),
            kritikler=services.kritik_stoklar()[:10],
            skt_yaklasanlar=list(services.skt_yaklasanlar(gun)[:10]),
            skt_uyari_gun=gun,
            son_hareketler=StokHareketi.objects.select_related(
                "malzeme", "malzeme__birim", "parti", "kaynak_depo", "hedef_depo"
            )[:10],
        )
    return render(request, "core/panel.html", ctx)
