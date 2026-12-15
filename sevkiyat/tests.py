from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from stok import services as stok
from stok.models import Birim, Depo, Malzeme, MalzemeBirimi, StokHareketi

from . import services
from .models import Arac, Yukleme, YuklemeSatiri

Tip = StokHareketi.Tip


class TemelVeri(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("admin", password="x")
        self.depo = Depo.objects.create(kod="MAMUL", ad="Mamul deposu")
        adet, koli = Birim.objects.get(kod="ADET"), Birim.objects.get(kod="KOLI")
        self.koli = koli
        self.nohut = Malzeme.objects.create(kod="M1", ad="Nohut konserve", tip="MAMUL", birim=adet)
        MalzemeBirimi.objects.create(malzeme=self.nohut, birim=koli, katsayi=24)
        self.palet = Malzeme.objects.create(kod="PLT", ad="Palet", tip="YARDIMCI", birim=adet, parti_takibi=False)
        bugun = timezone.localdate()
        self.l1 = stok.parti_bul_veya_olustur(malzeme=self.nohut, parti_no="L1", skt=bugun + timedelta(days=100))
        self.l2 = stok.parti_bul_veya_olustur(malzeme=self.nohut, parti_no="L2", skt=bugun + timedelta(days=30))
        for p, m in ((self.l1, 500), (self.l2, 200)):
            stok.hareket_kaydet(tip=Tip.GIRIS, malzeme=self.nohut, parti=p, hedef_depo=self.depo, miktar=m)
        stok.hareket_kaydet(tip=Tip.GIRIS, malzeme=self.palet, hedef_depo=self.depo, miktar=50)
        self.arac = Arac.objects.create(plaka="34 abc 123", sofor="Ali", kapasite_palet=20)

    def yukleme(self, *satirlar, tarih=None):
        y = Yukleme.objects.create(arac=self.arac, kaynak_depo=self.depo, musteri="Market A",
                                   tarih=tarih or timezone.localdate())
        for malzeme, miktar, *ek in satirlar:
            s = YuklemeSatiri(yukleme=y, malzeme=malzeme, miktar=miktar,
                              birim=ek[0] if ek else None, palet_sayisi=4)
            if not ek:
                s.birim = malzeme.birim
            services.satir_hazirla(s)
            s.save()
        return y


class ServisTestleri(TemelVeri):
    def test_plaka_ve_numara(self):
        y = self.yukleme((self.palet, 1))
        self.assertEqual(self.arac.plaka, "34 ABC 123")
        self.assertTrue(y.yukleme_no.startswith("YK"))
        self.assertEqual(y.sofor, "Ali")

    def test_onay_fefo_ile_birden_fazla_partiden_duser(self):
        y = self.yukleme((self.nohut, 10, self.koli), (self.palet, 5))  # 10 koli = 240 adet
        services.yukleme_onayla(y, self.user)
        y.refresh_from_db()
        self.assertEqual(y.durum, Yukleme.Durum.YUKLENDI)
        # SKT'si yakın L2 (200) önce biter, kalan 40 L1'den
        self.assertEqual(stok.mevcut_miktar(self.nohut, self.depo, self.l2), 0)
        self.assertEqual(stok.mevcut_miktar(self.nohut, self.depo, self.l1), Decimal("460"))
        self.assertEqual(stok.mevcut_miktar(self.palet, self.depo), Decimal("45"))
        satir = y.satirlar.get(malzeme=self.nohut)
        self.assertEqual(satir.ana_miktar, Decimal("240"))
        self.assertEqual(satir.hareketler.count(), 2)
        self.assertIn("L2", satir.partiler_metni)

    def test_yetersiz_stokta_hicbir_sey_dusulmez(self):
        y = self.yukleme((self.palet, 5), (self.nohut, 800))
        with self.assertRaises(ValidationError):
            services.yukleme_onayla(y, self.user)
        y.refresh_from_db()
        self.assertEqual(y.durum, Yukleme.Durum.TASLAK)
        self.assertEqual(stok.mevcut_miktar(self.palet, self.depo), Decimal("50"))

    def test_iki_kez_onaylanamaz(self):
        y = self.yukleme((self.palet, 5))
        services.yukleme_onayla(y, self.user)
        with self.assertRaises(ValidationError):
            services.yukleme_onayla(y, self.user)

    def test_iptal_stogu_geri_alir(self):
        y = self.yukleme((self.nohut, 300), (self.palet, 5))
        services.yukleme_onayla(y, self.user)
        services.yukleme_iptal(y, self.user, "Müşteri iptal etti")
        y.refresh_from_db()
        self.assertEqual(y.durum, Yukleme.Durum.IPTAL)
        self.assertEqual(stok.mevcut_miktar(self.nohut, self.depo, self.l1), Decimal("500"))
        self.assertEqual(stok.mevcut_miktar(self.nohut, self.depo, self.l2), Decimal("200"))
        self.assertEqual(stok.mevcut_miktar(self.palet, self.depo), Decimal("50"))
        self.assertIn("Müşteri iptal etti", y.aciklama)

    def test_gunluk_rapor_ve_donem_ozeti(self):
        bugun = timezone.localdate()
        y1 = self.yukleme((self.nohut, 100), (self.palet, 5))
        arac2 = Arac.objects.create(plaka="06 XY 1")
        y2 = Yukleme.objects.create(arac=arac2, kaynak_depo=self.depo)
        s = YuklemeSatiri(yukleme=y2, malzeme=self.nohut, miktar=2, birim=self.koli)
        services.satir_hazirla(s)
        s.save()
        self.yukleme((self.palet, 1))  # taslak: rapora girmez
        services.yukleme_onayla(y1, self.user)
        services.yukleme_onayla(y2, self.user)
        r = services.gunluk_rapor(bugun)
        self.assertEqual(r["arac_sayisi"], 2)
        self.assertEqual(r["yukleme_sayisi"], 2)
        urun = {u.kod: u for u in r["urunler"]}
        self.assertEqual(urun["M1"].miktar, Decimal("148"))  # 100 + 2 koli*24
        self.assertEqual(urun["M1"].arac_sayisi, 2)
        self.assertEqual(urun["PLT"].miktar, Decimal("5"))
        self.assertEqual(dict(r["birim_toplamlari"])["ADET"], Decimal("153"))
        self.assertEqual(services.gunluk_rapor(bugun, sadece_yuklenen=False)["taslak_sayisi"], 1)
        oz = services.donem_ozeti(bugun - timedelta(days=7), bugun)
        self.assertEqual(len(oz["gunler"]), 1)
        self.assertEqual(oz["gunler"][0]["yukleme_sayisi"], 2)
        self.assertEqual(services.gunluk_rapor(bugun - timedelta(days=1))["yukleme_sayisi"], 0)

    def test_gecmis_tarihli_yukleme_hareket_tarihi(self):
        dun = timezone.localdate() - timedelta(days=1)
        y = self.yukleme((self.palet, 1), tarih=dun)
        services.yukleme_onayla(y, self.user)
        h = y.satirlar.get().hareketler.get()
        self.assertEqual(timezone.localtime(h.tarih).date(), dun)


class EkranTestleri(TemelVeri):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def form_verisi(self, **ek):
        d = {
            "tarih": timezone.localdate().isoformat(), "arac": self.arac.pk, "kaynak_depo": self.depo.pk,
            "musteri": "Market B", "sofor": "", "irsaliye_no": "IRS-1", "aciklama": "",
            "satirlar-TOTAL_FORMS": "2", "satirlar-INITIAL_FORMS": "0",
            "satirlar-MIN_NUM_FORMS": "1", "satirlar-MAX_NUM_FORMS": "1000",
            "satirlar-0-malzeme": self.nohut.pk, "satirlar-0-miktar": "5", "satirlar-0-birim": self.koli.pk,
            "satirlar-0-parti": "", "satirlar-0-palet_sayisi": "1",
            "satirlar-1-malzeme": self.palet.pk, "satirlar-1-miktar": "2", "satirlar-1-birim": "",
            "satirlar-1-parti": "", "satirlar-1-palet_sayisi": "",
        }
        d.update(ek)
        return d

    def test_taslak_kaydet_sonra_onayla(self):
        r = self.client.post(reverse("sevkiyat:yukleme_ekle"), self.form_verisi(taslak="1"))
        y = Yukleme.objects.get()
        self.assertRedirects(r, y.get_absolute_url())
        self.assertEqual(y.durum, Yukleme.Durum.TASLAK)
        self.assertEqual(y.satirlar.count(), 2)
        self.client.post(reverse("sevkiyat:yukleme_islem", args=[y.pk, "onayla"]))
        y.refresh_from_db()
        self.assertEqual(y.durum, Yukleme.Durum.YUKLENDI)
        self.assertEqual(stok.mevcut_miktar(self.palet, self.depo), Decimal("48"))

    def test_kaydet_ve_onayla_tek_adimda(self):
        self.client.post(reverse("sevkiyat:yukleme_ekle"), self.form_verisi(onayla="1"))
        y = Yukleme.objects.get()
        self.assertEqual(y.durum, Yukleme.Durum.YUKLENDI)

    def test_yetersiz_stokta_form_hata_verir_kayit_olusmaz(self):
        r = self.client.post(reverse("sevkiyat:yukleme_ekle"), self.form_verisi(
            onayla="1", **{"satirlar-1-miktar": "999"}))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Yetersiz stok")
        self.assertFalse(Yukleme.objects.exists())

    def test_sayfalar_acilir(self):
        y = self.yukleme((self.nohut, 10))
        services.yukleme_onayla(y, self.user)
        for url in [
            reverse("sevkiyat:gunluk_rapor"), reverse("sevkiyat:gunluk_rapor") + "?tarih=2020-01-01&taslak=1",
            reverse("sevkiyat:gunluk_rapor") + "?tarih=hatali",
            reverse("sevkiyat:gunluk_rapor_csv"), reverse("sevkiyat:donem_ozeti"),
            reverse("sevkiyat:donem_ozeti") + "?format=csv", reverse("sevkiyat:yukleme_liste") + "?q=M1",
            reverse("sevkiyat:yukleme_detay", args=[y.pk]), reverse("sevkiyat:yukleme_ekle"),
            reverse("sevkiyat:arac_liste"), reverse("sevkiyat:arac_ekle"), reverse("core:panel"),
            reverse("stok:urun_kayit"), reverse("stok:excel_aktar"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        csv = self.client.get(reverse("sevkiyat:gunluk_rapor_csv")).content.decode()
        self.assertIn("34 ABC 123", csv)
        self.assertIn("Nohut konserve", csv)

    def test_yetkisiz_kullanici_onaylayamaz(self):
        call_command("rolleri_olustur", stdout=open("/dev/null", "w"))
        u = User.objects.create_user("okur", password="x")
        u.groups.add(Group.objects.get(name="Salt Okuma"))
        self.client.force_login(u)
        y = self.yukleme((self.palet, 1))
        self.assertEqual(self.client.get(reverse("sevkiyat:gunluk_rapor")).status_code, 200)
        self.assertEqual(self.client.get(reverse("sevkiyat:yukleme_ekle")).status_code, 403)
        self.client.post(reverse("sevkiyat:yukleme_islem", args=[y.pk, "onayla"]))
        y.refresh_from_db()
        self.assertEqual(y.durum, Yukleme.Durum.TASLAK)
