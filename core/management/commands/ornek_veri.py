from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from hammadde import services as hm
from hammadde.models import MalKabul, SatinAlmaSiparisi, SiparisSatiri, Tedarikci, TedarikciMalzeme
from stok import services
from stok.models import Birim, Depo, Kategori, Malzeme, MalzemeBirimi, StokHareketi

D = Decimal


class Command(BaseCommand):
    help = "Denemek için örnek depo, malzeme, tedarikçi, sipariş ve stok hareketleri oluşturur."

    @transaction.atomic
    def handle(self, *args, **options):
        if Malzeme.objects.exists():
            self.stdout.write(self.style.WARNING("Veri zaten var; örnek veri eklenmedi."))
            return
        kullanici = get_user_model().objects.filter(is_superuser=True).first()
        b = {k: Birim.objects.get_or_create(kod=k, defaults={"ad": k.title()})[0]
             for k in ["KG", "LT", "ADET", "KOLI", "CUVAL", "PALET"]}
        kat = {a: Kategori.objects.create(ad=a) for a in
               ["Un & Tahıl", "Süt Ürünleri", "Yağlar", "Şekerler", "Ambalaj", "Bisküvi"]}
        d_ham = Depo.objects.create(kod="HD01", ad="Hammadde Deposu", tip=Depo.Tip.HAMMADDE)
        d_sog = Depo.objects.create(kod="SD01", ad="Soğuk Hava Deposu", tip=Depo.Tip.SOGUK,
                                    sicaklik_min=2, sicaklik_max=8)
        d_amb = Depo.objects.create(kod="AD01", ad="Ambalaj Deposu", tip=Depo.Tip.AMBALAJ)
        d_mam = Depo.objects.create(kod="MD01", ad="Mamul Deposu", tip=Depo.Tip.MAMUL)
        d_kar = Depo.objects.create(kod="KR01", ad="Mal Kabul / Karantina", tip=Depo.Tip.KARANTINA)

        T = Malzeme.Tip
        # kod, ad, tip, kategori, ana birim, min, hedef, raf ömrü, depo, alternatif birimler
        tanimlar = [
            ("HM-001", "Buğday Unu Tip 550", T.HAMMADDE, "Un & Tahıl", "KG", 2000, 6000, 180, d_ham, {"CUVAL": 50}),
            ("HM-002", "Toz Şeker", T.HAMMADDE, "Şekerler", "KG", 1000, 3000, 720, d_ham, {"CUVAL": 50}),
            ("HM-003", "Tereyağı", T.HAMMADDE, "Süt Ürünleri", "KG", 300, 900, 60, d_sog, {"KOLI": 10}),
            ("HM-004", "Ayçiçek Yağı", T.HAMMADDE, "Yağlar", "LT", 500, 1500, 365, d_ham, {}),
            ("AM-001", "Bisküvi Ambalaj Filmi", T.AMBALAJ, "Ambalaj", "KG", 100, 400, None, d_amb, {}),
            ("AM-002", "Koli 24'lü", T.AMBALAJ, "Ambalaj", "ADET", 500, 2000, None, d_amb, {"PALET": 250}),
            ("MM-001", "Tereyağlı Bisküvi 150g", T.MAMUL, "Bisküvi", "ADET", 4800, None, 270, d_mam,
             {"KOLI": 24, "PALET": 1440}),
        ]
        bugun = timezone.localdate()
        m = {}
        for i, (kod, ad, tip, k, br, minimum, hedef, omur, depo, alt) in enumerate(tanimlar):
            malzeme = Malzeme.objects.create(
                kod=kod, ad=ad, tip=tip, kategori=kat[k], birim=b[br], min_stok=D(minimum),
                hedef_stok=D(hedef) if hedef else None, raf_omru_gun=omur,
                parti_takibi=tip != T.AMBALAJ, giris_kontrolu=tip == T.HAMMADDE,
                varsayilan_depo=depo,
            )
            for bk, katsayi in alt.items():
                MalzemeBirimi.objects.create(malzeme=malzeme, birim=b[bk], katsayi=D(katsayi))
            m[kod] = malzeme
            for j, oran in enumerate([D("1.5"), D("0.6")]):
                parti = None
                if malzeme.parti_takibi:
                    uretim = bugun - timedelta(days=(omur or 100) - 15 - j * 40)
                    parti = services.parti_bul_veya_olustur(
                        malzeme=malzeme, parti_no=f"{kod}-L{bugun:%y}{i}{j + 1:02d}", uretim_tarihi=uretim
                    )
                services.hareket_kaydet(
                    tip=StokHareketi.Tip.GIRIS, malzeme=malzeme, parti=parti, hedef_depo=depo,
                    miktar=(malzeme.min_stok * oran).quantize(D("1")), belge_no=f"ACILIS-{i}{j}",
                    aciklama="Açılış stoku (örnek)", kullanici=kullanici,
                )

        # Üretime çıkışlar: tereyağı ve koli kritik seviyenin altına iner
        for kod, depo, miktar in [("HM-003", d_sog, 400), ("AM-002", d_amb, 800)]:
            mz = m[kod]
            kaynak = services.fefo_partiler(mz, depo).first()
            services.hareket_kaydet(
                tip=StokHareketi.Tip.CIKIS, malzeme=mz, parti=kaynak.parti, kaynak_depo=depo,
                miktar=D(miktar), belge_no="URT-0001", aciklama="Üretime sevk (örnek)", kullanici=kullanici,
            )

        # Tedarikçiler
        un_ted = Tedarikci.objects.create(kod="T001", unvan="Anadolu Un Sanayi A.Ş.", onayli=True,
                                          sertifikalar="ISO 22000, Helal", son_denetim=bugun - timedelta(days=90),
                                          telefon="0332 000 00 00")
        sut_ted = Tedarikci.objects.create(kod="T002", unvan="Yayla Süt Ürünleri Ltd.", onayli=True,
                                           sertifikalar="FSSC 22000", son_denetim=bugun - timedelta(days=200))
        amb_ted = Tedarikci.objects.create(kod="T003", unvan="Ege Ambalaj San. Tic.", onayli=True,
                                           sertifikalar="BRC Packaging")
        Tedarikci.objects.create(kod="T004", unvan="Deneme Gıda (onay sürecinde)", onayli=False)
        for t, kod, sure, fiyat in [
            (un_ted, "HM-001", 3, "14.5"), (un_ted, "HM-002", 5, "32"), (sut_ted, "HM-003", 2, "380"),
            (un_ted, "HM-004", 4, "68"), (amb_ted, "AM-001", 10, "210"), (amb_ted, "AM-002", 7, "6.75"),
        ]:
            TedarikciMalzeme.objects.create(tedarikci=t, malzeme=m[kod], tedarik_suresi_gun=sure,
                                            son_fiyat=D(fiyat), tercihli=True)

        # Onaylı tereyağı siparişi: yarısı teslim alındı, kalite onayı bekliyor
        sip = SatinAlmaSiparisi.objects.create(tedarikci=sut_ted, teslim_tarihi=bugun + timedelta(days=2),
                                               olusturan=kullanici)
        satir = SiparisSatiri(siparis=sip, malzeme=m["HM-003"], miktar=D(60), birim=b["KOLI"], birim_fiyat=D(3800))
        hm.siparis_satiri_hazirla(satir)
        satir.save()
        hm.siparis_onayla(sip, kullanici)
        hm.mal_kabul_kaydet(
            mal_kabul=MalKabul(tedarikci=sut_ted, siparis=sip, irsaliye_no="YS-2026-1187",
                               arac_plaka="42 ABC 123", arac_sicaklik=D("4.2"), karantina_depo=d_kar),
            satirlar=[hm.KabulSatiriGirdisi(
                malzeme=m["HM-003"], miktar=D(30), birim=b["KOLI"], siparis_satiri=satir,
                parti_no="YS-TY-2611", uretim_tarihi=bugun - timedelta(days=3),
            )],
            kullanici=kullanici,
        )
        self.stdout.write(self.style.SUCCESS("Örnek veri oluşturuldu."))
