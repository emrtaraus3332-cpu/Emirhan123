from django.contrib import admin

from .models import Arac, Yukleme, YuklemeSatiri


@admin.register(Arac)
class AracAdmin(admin.ModelAdmin):
    list_display = ["plaka", "tip", "sofor", "firma", "kapasite_palet", "aktif"]
    list_filter = ["tip", "aktif"]
    search_fields = ["plaka", "sofor", "firma"]


class YuklemeSatiriInline(admin.TabularInline):
    model = YuklemeSatiri
    extra = 0
    readonly_fields = ["ana_miktar"]
    autocomplete_fields = ["malzeme"]


@admin.register(Yukleme)
class YuklemeAdmin(admin.ModelAdmin):
    list_display = ["yukleme_no", "tarih", "arac", "musteri", "kaynak_depo", "durum"]
    list_filter = ["durum", "tarih", "kaynak_depo"]
    search_fields = ["yukleme_no", "irsaliye_no", "musteri", "arac__plaka"]
    readonly_fields = ["durum", "onaylayan", "yukleme_zamani"]
    inlines = [YuklemeSatiriInline]
