from django.contrib import admin

from .models import Birim, Depo, Kategori, Malzeme, MalzemeBirimi, Parti, StokBakiye, StokHareketi


@admin.register(Birim)
class BirimAdmin(admin.ModelAdmin):
    list_display = ["kod", "ad"]


@admin.register(Kategori)
class KategoriAdmin(admin.ModelAdmin):
    list_display = ["ad", "ust_kategori"]
    search_fields = ["ad"]


@admin.register(Depo)
class DepoAdmin(admin.ModelAdmin):
    list_display = ["kod", "ad", "tip", "sicaklik_min", "sicaklik_max", "aktif"]
    list_filter = ["tip", "aktif"]
    search_fields = ["kod", "ad"]


class MalzemeBirimiInline(admin.TabularInline):
    model = MalzemeBirimi
    extra = 1


@admin.register(Malzeme)
class MalzemeAdmin(admin.ModelAdmin):
    inlines = [MalzemeBirimiInline]
    list_display = ["kod", "ad", "tip", "kategori", "birim", "min_stok", "parti_takibi", "aktif"]
    list_filter = ["tip", "kategori", "parti_takibi", "aktif"]
    search_fields = ["kod", "ad", "barkod"]


@admin.register(Parti)
class PartiAdmin(admin.ModelAdmin):
    list_display = ["parti_no", "malzeme", "uretim_tarihi", "skt", "tedarikci"]
    list_filter = ["malzeme__tip"]
    search_fields = ["parti_no", "malzeme__kod", "malzeme__ad"]
    date_hierarchy = "skt"


class SaltOkunurAdmin(admin.ModelAdmin):
    """Bakiye ve hareketler yalnızca uygulama servisleri üzerinden değişir."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StokBakiye)
class StokBakiyeAdmin(SaltOkunurAdmin):
    list_display = ["malzeme", "parti", "depo", "miktar", "guncelleme"]
    list_filter = ["depo"]
    search_fields = ["malzeme__kod", "malzeme__ad", "parti__parti_no"]


@admin.register(StokHareketi)
class StokHareketiAdmin(SaltOkunurAdmin):
    list_display = ["tarih", "tip", "malzeme", "parti", "kaynak_depo", "hedef_depo", "miktar", "kullanici"]
    list_filter = ["tip", "kaynak_depo", "hedef_depo"]
    search_fields = ["malzeme__kod", "malzeme__ad", "parti__parti_no", "belge_no"]
    date_hierarchy = "tarih"
