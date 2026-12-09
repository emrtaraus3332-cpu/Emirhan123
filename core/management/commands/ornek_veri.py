from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from stok import services
from stok.models import Birim, Depo, Kategori, Malzeme, StokHareketi


class Command(BaseCommand):
    help = "Denemek için örnek birim, depo, malzeme ve stok hareketleri oluşturur."

    @transaction.atomic
    def handle(self, *args, **options):
        if Malzeme.objects.exists():
            self.stdout.write(self.style.WARNING("Veri zaten var; örnek veri eklenmedi."))
            return
        b = {k: Birim.objects.create(kod=k, ad=a) for k, a in
             [("KG", "Kilogram"), ("LT", "Litre"), ("AD", "Adet"), ("KOLI", "Koli")]}
        kat = {a: Kategori.objects.create(ad=a) for a in
               ["Un & Tahıl", "Süt Ürünleri", "Yağlar", "Şekerler", "Ambalaj", "Bisküvi"]}
        d_ham = Depo.objects.create(kod="HD01", ad="Hammadde Deposu", tip=Depo.Tip.HAMMADDE)
        d_sog = Depo.objects.create(kod="SD01", ad="Soğuk Hava Deposu", tip=Depo.Tip.SOGUK,
                                    sicaklik_min=2, sicaklik_max=8)
        d_amb = Depo.objects.create(kod="AD01", ad="Ambalaj Deposu", tip=Depo.Tip.AMBALAJ)
        d_mam = Depo.objects.create(kod="MD01", ad="Mamul Deposu", tip=Depo.Tip.MAMUL)
        Depo.objects.create(kod="KR01", ad="Karantina Alanı", tip=Depo.Tip.KARANTINA)

        T = Malzeme.Tip
        malzemeler = [
            ("HM-001", "Buğday Unu Tip 550", T.HAMMADDE, "Un & Tahıl", "KG", 2000, 180, d_ham),
            ("HM-002", "Toz Şeker", T.HAMMADDE, "Şekerler", "KG", 1000, 720, d_ham),
            ("HM-003", "Tereyağı", T.HAMMADDE, "Süt Ürünleri", "KG", 300, 60, d_sog),
            ("HM-004", "Ayçiçek Yağı", T.HAMMADDE, "Yağlar", "LT", 500, 365, d_ham),
            ("AM-001", "Bisküvi Ambalaj Filmi", T.AMBALAJ, "Ambalaj", "KG", 100, None, d_amb),
            ("MM-001", "Tereyağlı Bisküvi 150g", T.MAMUL, "Bisküvi", "KOLI", 200, 270, d_mam),
        ]
        bugun = timezone.localdate()
        for i, (kod, ad, tip, k, br, minimum, omur, depo) in enumerate(malzemeler):
            m = Malzeme.objects.create(
                kod=kod, ad=ad, tip=tip, kategori=kat[k], birim=b[br],
                min_stok=Decimal(minimum), raf_omru_gun=omur, parti_takibi=tip != T.AMBALAJ,
            )
            for j, oran in enumerate([Decimal("1.5"), Decimal("0.6")]):
                parti = None
                if m.parti_takibi:
                    uretim = bugun - timedelta(days=(omur or 100) - 15 - j * 40)
                    parti = services.parti_bul_veya_olustur(
                        malzeme=m, parti_no=f"{kod}-L{bugun:%y}{i}{j + 1:02d}",
                        uretim_tarihi=uretim,
                    )
                services.hareket_kaydet(
                    tip=StokHareketi.Tip.GIRIS, malzeme=m, parti=parti, hedef_depo=depo,
                    miktar=(m.min_stok * oran).quantize(Decimal("1")), belge_no=f"IRS-{100 + i}{j}",
                    aciklama="Örnek veri",
                )
        # Üretime çıkış: tereyağını kritik seviyenin altına düşürür (FEFO partisinden)
        tereyagi = Malzeme.objects.get(kod="HM-003")
        ilk = services.fefo_partiler(tereyagi, d_sog).first()
        services.hareket_kaydet(
            tip=StokHareketi.Tip.CIKIS, malzeme=tereyagi, parti=ilk.parti, kaynak_depo=d_sog,
            miktar=Decimal("400"), belge_no="URT-0001", aciklama="Üretime sevk (örnek)",
        )
        self.stdout.write(self.style.SUCCESS("Örnek veri oluşturuldu."))
