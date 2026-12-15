from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from stok import ice_aktarma
from stok.models import Depo


class Command(BaseCommand):
    help = (
        "Excel'den (STOK_KODU, STOK_ADI, MIKTAR, BIRIM) ürün kartlarını aktarır. "
        "--depo verilirse miktarlar o depoya stok olarak işlenir."
    )

    def add_arguments(self, parser):
        parser.add_argument("dosya", help=".xlsx dosya yolu")
        parser.add_argument("--depo", help="Stok miktarlarının işleneceği depo kodu")
        parser.add_argument("--sadece-kart", action="store_true", help="Yalnızca ürün kartlarını aç")

    def handle(self, dosya, depo=None, sadece_kart=False, **opts):
        depo_nesne = None
        if depo:
            depo_nesne = Depo.objects.filter(kod=depo).first()
            if depo_nesne is None:
                raise CommandError(f"Depo bulunamadı: {depo}")
        stok_aktar = bool(depo_nesne) and not sadece_kart
        try:
            with open(dosya, "rb") as f:
                satirlar = ice_aktarma.excel_oku(f)
            sonuc = ice_aktarma.ice_aktar(satirlar, depo=depo_nesne, stok_aktar=stok_aktar)
        except (OSError, ValidationError) as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(
            f"{len(satirlar)} satır okundu: {sonuc.yeni} yeni ürün, {sonuc.guncellenen} ad güncellendi, "
            f"{sonuc.stok_giris} açılış girişi, {sonuc.stok_duzeltme} stok düzeltmesi, "
            f"{sonuc.degismeyen_stok} stok zaten güncel."
        ))
        for h in sonuc.hatalar:
            self.stdout.write(self.style.WARNING(h))
