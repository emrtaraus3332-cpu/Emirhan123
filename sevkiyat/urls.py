from django.urls import path

from . import views

app_name = "sevkiyat"

urlpatterns = [
    path("gunluk/", views.gunluk_rapor, name="gunluk_rapor"),
    path("gunluk.csv", views.gunluk_rapor_csv, name="gunluk_rapor_csv"),
    path("ozet/", views.donem_ozeti, name="donem_ozeti"),
    path("yuklemeler/", views.YuklemeListe.as_view(), name="yukleme_liste"),
    path("yuklemeler/yeni/", views.yukleme_ekle, name="yukleme_ekle"),
    path("yuklemeler/<int:pk>/", views.YuklemeDetay.as_view(), name="yukleme_detay"),
    path("yuklemeler/<int:pk>/duzenle/", views.yukleme_duzenle, name="yukleme_duzenle"),
    path("yuklemeler/<int:pk>/<str:islem>/", views.yukleme_islem, name="yukleme_islem"),
    path("araclar/", views.AracListe.as_view(), name="arac_liste"),
    path("araclar/yeni/", views.arac_ekle, name="arac_ekle"),
    path("araclar/<int:pk>/duzenle/", views.arac_duzenle, name="arac_duzenle"),
]
