from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone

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
    if request.user.has_perm("sevkiyat.view_yukleme"):
        from sevkiyat.services import gunluk_rapor

        r = gunluk_rapor(timezone.localdate(), sadece_yuklenen=False)
        ctx["sevkiyat"] = {k: r[k] for k in ("arac_sayisi", "yukleme_sayisi", "taslak_sayisi", "birim_toplamlari", "toplam_palet")}
    return render(request, "core/panel.html", ctx)
