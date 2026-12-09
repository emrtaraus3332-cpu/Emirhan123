from django.urls import path

from . import views

app_name = "hammadde"

urlpatterns = [
    path("tedarikciler/", views.TedarikciListe.as_view(), name="tedarikci_liste"),
    path("tedarikciler/yeni/", views.tedarikci_ekle, name="tedarikci_ekle"),
    path("tedarikciler/<int:pk>/", views.TedarikciDetay.as_view(), name="tedarikci_detay"),
    path("tedarikciler/<int:pk>/duzenle/", views.tedarikci_duzenle, name="tedarikci_duzenle"),
    path("siparisler/", views.SiparisListe.as_view(), name="siparis_liste"),
    path("siparisler/yeni/", views.siparis_ekle, name="siparis_ekle"),
    path("siparisler/<int:pk>/", views.SiparisDetay.as_view(), name="siparis_detay"),
    path("siparisler/<int:pk>/duzenle/", views.siparis_duzenle, name="siparis_duzenle"),
    path("siparisler/<int:pk>/<str:islem>/", views.siparis_islem, name="siparis_islem"),
    path("mal-kabul/", views.MalKabulListe.as_view(), name="malkabul_liste"),
    path("mal-kabul/yeni/", views.malkabul_ekle, name="malkabul_ekle"),
    path("mal-kabul/<int:pk>/", views.MalKabulDetay.as_view(), name="malkabul_detay"),
    path("kalite/", views.kalite_bekleyenler, name="kalite_bekleyenler"),
    path("kalite/<int:satir_pk>/", views.kalite_kontrol, name="kalite_kontrol"),
    path("ihtiyac-plani/", views.ihtiyac_plani, name="ihtiyac_plani"),
]
