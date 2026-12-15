from django.urls import path

from . import views

app_name = "stok"

urlpatterns = [
    path("depolar/", views.DepoListe.as_view(), name="depo_liste"),
    path("depolar/yeni/", views.DepoEkle.as_view(), name="depo_ekle"),
    path("depolar/<int:pk>/duzenle/", views.DepoDuzenle.as_view(), name="depo_duzenle"),
    path("malzemeler/", views.MalzemeListe.as_view(), name="malzeme_liste"),
    path("malzemeler/yeni/", views.MalzemeEkle.as_view(), name="malzeme_ekle"),
    path("urun-kayit/", views.urun_kayit, name="urun_kayit"),
    path("excel-aktar/", views.excel_aktar, name="excel_aktar"),
    path("malzemeler/<int:pk>/", views.MalzemeDetay.as_view(), name="malzeme_detay"),
    path("malzemeler/<int:pk>/duzenle/", views.MalzemeDuzenle.as_view(), name="malzeme_duzenle"),
    path("hareketler/", views.HareketListe.as_view(), name="hareket_liste"),
    path("hareketler/yeni/<str:tip>/", views.hareket_ekle, name="hareket_ekle"),
    path("sayim/", views.sayim, name="sayim"),
    path("rapor/stok-durumu/", views.stok_durumu, name="stok_durumu"),
    path("rapor/stok-durumu.csv", views.stok_durumu_csv, name="stok_durumu_csv"),
    path("rapor/skt/", views.skt_raporu, name="skt_raporu"),
    path("rapor/kritik-stok/", views.kritik_stok_raporu, name="kritik_stok"),
    path("api/partiler/", views.api_partiler, name="api_partiler"),
]
