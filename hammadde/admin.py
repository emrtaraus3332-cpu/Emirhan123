from django.contrib import admin

from .models import (
    KaliteKontrol,
    MalKabul,
    MalKabulSatiri,
    SatinAlmaSiparisi,
    SiparisSatiri,
    Tedarikci,
    TedarikciMalzeme,
)


class TedarikciMalzemeInline(admin.TabularInline):
    model = TedarikciMalzeme
    extra = 0
    autocomplete_fields = ["malzeme"]


@admin.register(Tedarikci)
class TedarikciAdmin(admin.ModelAdmin):
    list_display = ["kod", "unvan", "onayli", "son_denetim", "telefon", "aktif"]
    list_filter = ["onayli", "aktif"]
    search_fields = ["kod", "unvan", "vergi_no"]
    inlines = [TedarikciMalzemeInline]


class SiparisSatiriInline(admin.TabularInline):
    model = SiparisSatiri
    extra = 0
    readonly_fields = ["ana_miktar", "teslim_alinan"]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SatinAlmaSiparisi)
class SatinAlmaSiparisiAdmin(admin.ModelAdmin):
    """Siparişler uygulama ekranlarından yönetilir; burada salt okunur."""

    list_display = ["siparis_no", "tedarikci", "siparis_tarihi", "teslim_tarihi", "durum"]
    list_filter = ["durum"]
    search_fields = ["siparis_no", "tedarikci__unvan"]
    inlines = [SiparisSatiriInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class MalKabulSatiriInline(admin.TabularInline):
    model = MalKabulSatiri
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(MalKabul)
class MalKabulAdmin(admin.ModelAdmin):
    list_display = ["kabul_no", "tedarikci", "tarih", "irsaliye_no", "siparis"]
    search_fields = ["kabul_no", "irsaliye_no", "tedarikci__unvan"]
    inlines = [MalKabulSatiriInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(KaliteKontrol)
class KaliteKontrolAdmin(admin.ModelAdmin):
    list_display = ["satir", "tarih", "kontrol_eden", "kabul_miktar", "red_miktar", "red_islemi"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
