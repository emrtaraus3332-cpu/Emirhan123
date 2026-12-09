from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Birim, Depo, Malzeme, StokBakiye, StokHareketi

Tip = StokHareketi.Tip


class TemelVeri(TestCase):
    def setUp(self):
        self.kg = Birim.objects.create(kod="KG", ad="Kilogram")
        self.d1 = Depo.objects.create(kod="D1", ad="Hammadde")
        self.d2 = Depo.objects.create(kod="D2", ad="Üretim")
        self.un = Malzeme.objects.create(
            kod="UN", ad="Un", tip=Malzeme.Tip.HAMMADDE, birim=self.kg,
            min_stok=Decimal("100"), raf_omru_gun=180,
        )
        self.koli = Malzeme.objects.create(
            kod="KOLI", ad="Koli", tip=Malzeme.Tip.AMBALAJ, birim=self.kg, parti_takibi=False
        )

    def parti(self, no, skt=None, uretim=None):
        return services.parti_bul_veya_olustur(
            malzeme=self.un, parti_no=no, uretim_tarihi=uretim, skt=skt
        )

    def giris(self, miktar, parti=None, depo=None, malzeme=None):
        return services.hareket_kaydet(
            tip=Tip.GIRIS, malzeme=malzeme or self.un, parti=parti,
            hedef_depo=depo or self.d1, miktar=miktar,
        )


class ServisTestleri(TemelVeri):
    def test_giris_cikis_bakiye(self):
        p = self.parti("L1")
        self.giris(50, p)
        services.hareket_kaydet(tip=Tip.CIKIS, malzeme=self.un, parti=p, kaynak_depo=self.d1, miktar=20)
        self.assertEqual(services.mevcut_miktar(self.un, self.d1, p), Decimal("30"))
        self.assertEqual(StokHareketi.objects.count(), 2)

    def test_yetersiz_stok_reddedilir(self):
        p = self.parti("L1")
        self.giris(10, p)
        with self.assertRaises(ValidationError):
            services.hareket_kaydet(tip=Tip.CIKIS, malzeme=self.un, parti=p, kaynak_depo=self.d1, miktar=11)
        self.assertEqual(services.mevcut_miktar(self.un, self.d1, p), Decimal("10"))
        self.assertEqual(StokHareketi.objects.count(), 1)

    def test_transfer(self):
        p = self.parti("L1")
        self.giris(40, p)
        services.hareket_kaydet(
            tip=Tip.TRANSFER, malzeme=self.un, parti=p, kaynak_depo=self.d1, hedef_depo=self.d2, miktar=15
        )
        self.assertEqual(services.mevcut_miktar(self.un, self.d1, p), Decimal("25"))
        self.assertEqual(services.mevcut_miktar(self.un, self.d2, p), Decimal("15"))

    def test_ayni_depoya_transfer_reddedilir(self):
        p = self.parti("L1")
        self.giris(40, p)
        with self.assertRaises(ValidationError):
            services.hareket_kaydet(
                tip=Tip.TRANSFER, malzeme=self.un, parti=p, kaynak_depo=self.d1, hedef_depo=self.d1, miktar=1
            )

    def test_parti_takipli_malzeme_partisiz_reddedilir(self):
        with self.assertRaises(ValidationError):
            self.giris(10)

    def test_partisiz_malzeme(self):
        self.giris(5, malzeme=self.koli)
        self.giris(7, malzeme=self.koli)
        self.assertEqual(services.mevcut_miktar(self.koli, self.d1), Decimal("12"))
        self.assertEqual(StokBakiye.objects.filter(malzeme=self.koli).count(), 1)

    def test_skt_raf_omrunden_hesaplanir(self):
        p = self.parti("L1", uretim=date(2026, 1, 1))
        self.assertEqual(p.skt, date(2026, 1, 1) + timedelta(days=180))

    def test_fefo_sirasi(self):
        bugun = timezone.localdate()
        gec = self.parti("GEC", skt=bugun + timedelta(days=90))
        erken = self.parti("ERKEN", skt=bugun + timedelta(days=10))
        self.giris(5, gec)
        self.giris(5, erken)
        sira = [b.parti.parti_no for b in services.fefo_partiler(self.un, self.d1)]
        self.assertEqual(sira, ["ERKEN", "GEC"])

    def test_sayim_farki(self):
        p = self.parti("L1")
        self.giris(10, p)
        h = services.sayim_kaydet(malzeme=self.un, depo=self.d1, parti=p, sayilan_miktar=8)
        self.assertEqual(h.tip, Tip.SAYIM_EKSIK)
        self.assertEqual(h.miktar, Decimal("2"))
        h = services.sayim_kaydet(malzeme=self.un, depo=self.d1, parti=p, sayilan_miktar=12)
        self.assertEqual(h.tip, Tip.SAYIM_FAZLA)
        self.assertIsNone(services.sayim_kaydet(malzeme=self.un, depo=self.d1, parti=p, sayilan_miktar=12))
        self.assertEqual(services.mevcut_miktar(self.un, self.d1, p), Decimal("12"))

    def test_kritik_ve_skt_raporlari(self):
        bugun = timezone.localdate()
        p = self.parti("L1", skt=bugun + timedelta(days=5))
        self.giris(50, p)
        self.assertEqual([k.malzeme for k in services.kritik_stoklar()], [self.un])
        self.assertEqual(list(services.skt_yaklasanlar(30).values_list("parti__parti_no", flat=True)), ["L1"])
        self.assertEqual(list(services.skt_yaklasanlar(3)), [])


class GorunumTestleri(TemelVeri):
    def setUp(self):
        super().setUp()
        call_command("rolleri_olustur", stdout=StringIO())
        self.depocu = User.objects.create_user("depocu", password="x")
        self.depocu.groups.add(Group.objects.get(name="Depo Sorumlusu"))
        self.okuyucu = User.objects.create_user("okur", password="x")
        self.okuyucu.groups.add(Group.objects.get(name="Salt Okuma"))

    def test_giris_gerektirir(self):
        r = self.client.get(reverse("stok:stok_durumu"))
        self.assertEqual(r.status_code, 302)

    def test_sayfalar_acilir(self):
        p = self.parti("L1", skt=timezone.localdate() + timedelta(days=3))
        self.giris(20, p)
        self.client.force_login(self.depocu)
        for ad in ["stok_durumu", "hareket_liste", "malzeme_liste", "depo_liste", "skt_raporu",
                   "kritik_stok", "sayim", "stok_durumu_csv"]:
            self.assertEqual(self.client.get(reverse(f"stok:{ad}")).status_code, 200, ad)
        self.assertEqual(self.client.get(reverse("core:panel")).status_code, 200)
        self.assertEqual(self.client.get(self.un.get_absolute_url()).status_code, 200)
        for t in ["GIRIS", "CIKIS", "TRANSFER", "FIRE"]:
            self.assertEqual(self.client.get(reverse("stok:hareket_ekle", args=[t])).status_code, 200)

    def test_form_ile_giris_ve_cikis(self):
        self.client.force_login(self.depocu)
        r = self.client.post(reverse("stok:hareket_ekle", args=["GIRIS"]), {
            "tarih": "2026-12-01T10:00", "malzeme": self.un.pk, "hedef_depo": self.d1.pk,
            "parti_no": "LOT-9", "uretim_tarihi": "2026-11-01", "miktar": "25.5",
        })
        self.assertRedirects(r, reverse("stok:hareket_liste"))
        h = StokHareketi.objects.get()
        self.assertEqual(h.kullanici, self.depocu)
        self.assertEqual(h.parti.skt, date(2026, 11, 1) + timedelta(days=180))

        r = self.client.post(reverse("stok:hareket_ekle", args=["CIKIS"]), {
            "tarih": "2026-12-02T10:00", "malzeme": self.un.pk, "kaynak_depo": self.d1.pk,
            "parti": h.parti.pk, "miktar": "100",
        })
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Yetersiz stok")

    def test_salt_okuma_hareket_ekleyemez(self):
        self.client.force_login(self.okuyucu)
        self.assertEqual(self.client.get(reverse("stok:stok_durumu")).status_code, 200)
        self.assertEqual(self.client.get(reverse("stok:hareket_ekle", args=["GIRIS"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("stok:malzeme_ekle")).status_code, 403)

    def test_api_partiler(self):
        p = self.parti("L1")
        self.giris(20, p)
        self.client.force_login(self.depocu)
        r = self.client.get(reverse("stok:api_partiler"), {"malzeme": self.un.pk, "depo": self.d1.pk})
        self.assertEqual(r.json()["partiler"][0]["id"], p.pk)

    def test_butce_menusu_sadece_yetkiliye(self):
        self.client.force_login(self.depocu)
        self.assertNotContains(self.client.get(reverse("core:panel")), "Bütçe")
        butceci = User.objects.create_user("butce", password="x")
        butceci.groups.add(Group.objects.get(name="Bütçe Kullanıcısı"))
        self.client.force_login(butceci)
        self.assertContains(self.client.get(reverse("core:panel")), "Bütçe")
