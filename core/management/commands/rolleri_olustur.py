from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

STOK = ["birim", "kategori", "depo", "malzeme", "malzemebirimi", "parti", "stokbakiye", "stokhareketi"]
HAMMADDE = ["tedarikci", "tedarikcimalzeme", "satinalmasiparisi", "siparissatiri",
            "malkabul", "malkabulsatiri", "kalitekontrol"]
SEVKIYAT = ["arac", "yukleme", "yuklemesatiri"]


def izin(app, *kodlar):
    return list(Permission.objects.filter(content_type__app_label=app, codename__in=kodlar))


def model_izinleri(app, eylemler, modeller):
    return izin(app, *[f"{e}_{m}" for e in eylemler for m in modeller])


class Command(BaseCommand):
    help = "Standart kullanıcı rollerini (grupları) ve izinlerini oluşturur/günceller."

    def handle(self, *args, **options):
        stok_okuma = model_izinleri("stok", ["view"], STOK)
        stok_tam = model_izinleri("stok", ["view", "add", "change"], STOK)
        stok_hareket = model_izinleri("stok", ["add"], ["stokhareketi"])
        hm_okuma = model_izinleri("hammadde", ["view"], HAMMADDE)
        hm_tam = model_izinleri("hammadde", ["view", "add", "change"], HAMMADDE)
        satinalma = hm_okuma + model_izinleri(
            "hammadde", ["add", "change"], ["tedarikci", "tedarikcimalzeme", "satinalmasiparisi", "siparissatiri"]
        )
        mal_kabul = model_izinleri("hammadde", ["add"], ["malkabul", "malkabulsatiri"])
        siparis_onay = izin("hammadde", "siparis_onayla")
        kalite_onay = izin("hammadde", "kalite_onay", "add_kalitekontrol")
        sv_okuma = model_izinleri("sevkiyat", ["view"], SEVKIYAT)
        sv_tam = model_izinleri("sevkiyat", ["view", "add", "change"], SEVKIYAT)
        yukleme_onay = izin("sevkiyat", "yukleme_onayla")
        butce_erisim = izin("core", "butce_erisim")
        butce = butce_erisim + izin("core", "butce_duzenle")

        roller = {
            "Yönetici": stok_tam + hm_tam + siparis_onay + kalite_onay + butce + sv_tam + yukleme_onay,
            "Depo Sorumlusu": stok_tam + hm_okuma + mal_kabul + sv_tam + yukleme_onay,
            "Satın Alma": stok_okuma + satinalma,
            "Satın Alma Müdürü": stok_okuma + satinalma + siparis_onay,
            "Kalite Kontrol": stok_okuma + hm_okuma + kalite_onay,
            "Üretim Planlama": stok_okuma + stok_hareket + hm_okuma + sv_okuma,
            "Sevkiyat Planlama": stok_okuma + sv_tam + yukleme_onay,
            "Bütçe Kullanıcısı": butce_erisim + stok_okuma,
            "Salt Okuma": stok_okuma + hm_okuma + sv_okuma,
        }
        for ad, izinler in roller.items():
            grup, _ = Group.objects.get_or_create(name=ad)
            grup.permissions.set(izinler)
            self.stdout.write(self.style.SUCCESS(f"{ad}: {len(izinler)} izin"))
