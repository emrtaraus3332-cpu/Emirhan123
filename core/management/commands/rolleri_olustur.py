from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

STOK_MODELLERI = ["birim", "kategori", "depo", "malzeme", "parti", "stokbakiye", "stokhareketi"]


def _izinler(app, eylemler, modeller):
    kodlar = [f"{e}_{m}" for e in eylemler for m in modeller]
    return list(Permission.objects.filter(content_type__app_label=app, codename__in=kodlar))


class Command(BaseCommand):
    help = "Standart kullanıcı rollerini (grupları) ve izinlerini oluşturur/günceller."

    def handle(self, *args, **options):
        stok_okuma = _izinler("stok", ["view"], STOK_MODELLERI)
        stok_tam = _izinler("stok", ["view", "add", "change"], STOK_MODELLERI)
        butce_erisim = _izinler("core", ["butce"], ["erisim"])
        butce = butce_erisim + _izinler("core", ["butce"], ["duzenle"])
        roller = {
            "Yönetici": stok_tam + butce,
            "Depo Sorumlusu": stok_tam,
            "Üretim Planlama": stok_okuma + _izinler("stok", ["add"], ["stokhareketi"]),
            "Sevkiyat Planlama": stok_okuma,
            "Bütçe Kullanıcısı": butce_erisim + stok_okuma,
            "Salt Okuma": stok_okuma,
        }
        for ad, izinler in roller.items():
            grup, _ = Group.objects.get_or_create(name=ad)
            grup.permissions.set(izinler)
            self.stdout.write(self.style.SUCCESS(f"{ad}: {len(izinler)} izin"))
