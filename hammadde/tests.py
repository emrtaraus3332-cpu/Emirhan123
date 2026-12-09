from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from stok import services as stok
from stok.models import Birim, Depo, Malzeme, MalzemeBirimi, StokHareketi

from . import services
from .models import (
    KaliteKontrol,
    MalKabul,
    MalKabulSatiri,
    SatinAlmaSiparisi,
    SiparisSatiri,
    Tedarikci,
    TedarikciMalzeme,
)

D = Decimal
Durum = SatinAlmaSiparisi.Durum
KD = MalKabulSatiri.KaliteDurumu


class Temel(TestCase):
    def setUp(self):
        self.kg = Birim.objects.get(kod="KG")
        self.cuval = Birim.objects.get(kod="CUVAL")
        self.adet = Birim.objects.get(kod="ADET")
        self.depo = Depo.objects.create(kod="HD", ad="Hammadde", tip=Depo.Tip.HAMMADDE)
        self.kar = Depo.objects.create(kod="KR", ad="Karantina", tip=Depo.Tip.KARANTINA)
        self.un = Malzeme.objects.create(
            kod="UN", ad="Un", tip=Malzeme.Tip.HAMMADDE, birim=self.kg, min_stok=D(500),
            hedef_stok=D(2000), raf_omru_gun=180, varsayilan_depo=self.depo,
        )
        MalzemeBirimi.objects.create(malzeme=self.un, birim=self.cuval, katsayi=D(50))
        self.koli = Malzeme.objects.create(
            kod="KOLI", ad="Koli", tip=Malzeme.Tip.AMBALAJ, birim=self.adet, parti_takibi=False,
            giris_kontrolu=False, varsayilan_depo=self.depo, min_stok=D(100),
        )
        self.ted = Tedarikci.objects.create(kod="T1", unvan="Un A.Ş.", onayli=True)
        self.user = User.objects.create_user("u", password="x")

    def siparis(self, miktar=20, birim=None, malzeme=None, onayla=True):
        sip = SatinAlmaSiparisi.objects.create(tedarikci=self.ted)
        satir = SiparisSatiri(siparis=sip, malzeme=malzeme or self.un, miktar=D(miktar),
                              birim=birim or self.cuval)
        services.siparis_satiri_hazirla(satir)
        satir.save()
        if onayla:
            services.siparis_onayla(sip, self.user)
        sip.refresh_from_db()
        return sip, satir

    def kabul(self, sip, satir, miktar, birim=None, lot="LOT1", malzeme=None, **kw):
        mk = MalKabul(tedarikci=self.ted, siparis=sip, irsaliye_no="IRS1", karantina_depo=self.kar)
        services.mal_kabul_kaydet(
            mal_kabul=mk, kullanici=self.user,
            satirlar=[services.KabulSatiriGirdisi(
                malzeme=malzeme or self.un, miktar=D(miktar), birim=birim or self.cuval,
                siparis_satiri=satir, parti_no=lot, uretim_tarihi=timezone.localdate(), **kw)],
        )
        return mk


class BirimDonusumTestleri(Temel):
    def test_cevirme(self):
        self.assertEqual(stok.ana_birime_cevir(self.un, 3, self.cuval), D(150))
        self.assertEqual(stok.ana_birime_cevir(self.un, 3, self.kg), D(3))
        with self.assertRaises(ValidationError):
            stok.ana_birime_cevir(self.un, 3, self.adet)


class SiparisTestleri(Temel):
    def test_ana_miktar_hesaplanir(self):
        sip, satir = self.siparis(20)
        self.assertEqual(satir.ana_miktar, D(1000))
        self.assertEqual(sip.durum, Durum.ONAYLANDI)

    def test_onaysiz_tedarikci_onaylanamaz(self):
        self.ted.onayli = False
        self.ted.save()
        sip, _ = self.siparis(onayla=False)
        with self.assertRaises(ValidationError):
            services.siparis_onayla(sip, self.user)

    def test_kismi_ve_tam_teslim(self):
        sip, satir = self.siparis(20)
        self.kabul(sip, satir, 8)
        sip.refresh_from_db()
        satir.refresh_from_db()
        self.assertEqual(sip.durum, Durum.KISMI)
        self.assertEqual(satir.kalan, D(600))
        self.kabul(sip, satir, 12, lot="LOT2")
        sip.refresh_from_db()
        self.assertEqual(sip.durum, Durum.TAMAMLANDI)

    def test_taslak_siparise_mal_kabul_yapilamaz(self):
        sip, satir = self.siparis(onayla=False)
        with self.assertRaises(ValidationError):
            self.kabul(sip, satir, 1)


class MalKabulKaliteTestleri(Temel):
    def test_kontrol_gereken_karantinaya_girer(self):
        sip, satir = self.siparis(20)
        mk = self.kabul(sip, satir, 10)
        ks = mk.satirlar.get()
        self.assertEqual(ks.kalite_durumu, KD.BEKLIYOR)
        self.assertEqual(ks.ana_miktar, D(500))
        self.assertEqual(stok.mevcut_miktar(self.un, self.kar, ks.parti), D(500))
        self.assertEqual(stok.mevcut_miktar(self.un, self.depo, ks.parti), D(0))
        self.assertEqual(ks.parti.skt, timezone.localdate() + timedelta(days=180))

    def test_kontrol_gerekmeyen_dogrudan_depoya(self):
        mk = MalKabul(tedarikci=self.ted, irsaliye_no="X", karantina_depo=self.kar)
        services.mal_kabul_kaydet(mal_kabul=mk, kullanici=self.user, satirlar=[
            services.KabulSatiriGirdisi(malzeme=self.koli, miktar=D(300), birim=self.adet)])
        self.assertEqual(mk.satirlar.get().kalite_durumu, KD.ONAYLANDI)
        self.assertEqual(stok.mevcut_miktar(self.koli, self.depo), D(300))

    def test_skt_gecmis_reddedilir(self):
        sip, satir = self.siparis()
        with self.assertRaises(ValidationError):
            self.kabul(sip, satir, 1, skt=timezone.localdate() - timedelta(days=1))
        self.assertFalse(MalKabul.objects.exists())

    def _kk(self, kabul, red, **kw):
        alanlar = dict(ambalaj_uygun=True, etiket_uygun=True, sicaklik_uygun=True,
                       duyusal_uygun=True, belge_uygun=True)
        alanlar.update(kw)
        return KaliteKontrol(kabul_miktar=D(kabul), red_miktar=D(red), **alanlar)

    def test_kalite_onay_ve_kismi_red(self):
        sip, satir = self.siparis(20)
        mk = self.kabul(sip, satir, 20)  # 1000 kg
        ks = mk.satirlar.get()
        services.kalite_kontrol_kaydet(
            satir=ks, kullanici=self.user,
            kontrol=self._kk(900, 100, red_islemi="IADE", red_nedeni="Yırtık çuval"),
        )
        ks.refresh_from_db()
        self.assertEqual(ks.kalite_durumu, KD.KISMI_RED)
        self.assertEqual(stok.mevcut_miktar(self.un, self.depo, ks.parti), D(900))
        self.assertEqual(stok.mevcut_miktar(self.un, self.kar, ks.parti), D(0))
        # İade edilen 100 kg siparişten tekrar beklenir
        satir.refresh_from_db()
        sip.refresh_from_db()
        self.assertEqual(satir.kalan, D(100))
        self.assertEqual(sip.durum, Durum.KISMI)
        self.assertTrue(
            StokHareketi.objects.filter(tip=StokHareketi.Tip.CIKIS, aciklama__contains="iade").exists()
        )

    def test_kalite_kurallari(self):
        sip, satir = self.siparis(20)
        ks = self.kabul(sip, satir, 2).satirlar.get()  # 100 kg
        with self.assertRaises(ValidationError):  # toplam tutmuyor
            services.kalite_kontrol_kaydet(satir=ks, kullanici=self.user, kontrol=self._kk(50, 0))
        with self.assertRaises(ValidationError):  # uygunsuzluk varken kabul
            services.kalite_kontrol_kaydet(satir=ks, kullanici=self.user,
                                           kontrol=self._kk(100, 0, etiket_uygun=False))
        with self.assertRaises(ValidationError):  # red nedeni yok
            services.kalite_kontrol_kaydet(satir=ks, kullanici=self.user,
                                           kontrol=self._kk(0, 100, red_islemi="IMHA"))
        services.kalite_kontrol_kaydet(
            satir=ks, kullanici=self.user,
            kontrol=self._kk(0, 100, etiket_uygun=False, red_islemi="IMHA", red_nedeni="Etiketsiz"),
        )
        ks.refresh_from_db()
        self.assertEqual(ks.kalite_durumu, KD.RED)
        self.assertTrue(StokHareketi.objects.filter(tip=StokHareketi.Tip.FIRE).exists())
        with self.assertRaises(ValidationError):  # ikinci kez kontrol
            services.kalite_kontrol_kaydet(satir=ks, kullanici=self.user, kontrol=self._kk(100, 0))


class IhtiyacPlaniTestleri(Temel):
    def test_oneri_ve_siparis_olusturma(self):
        TedarikciMalzeme.objects.create(tedarikci=self.ted, malzeme=self.un, tedarik_suresi_gun=5,
                                        son_fiyat=D("14.5"), tercihli=True)
        p = stok.parti_bul_veya_olustur(malzeme=self.un, parti_no="A")
        stok.hareket_kaydet(tip=StokHareketi.Tip.GIRIS, malzeme=self.un, parti=p, hedef_depo=self.depo, miktar=200)
        plan = {r.malzeme.kod: r for r in services.ihtiyac_plani()}
        self.assertEqual(plan["UN"].oneri, D(1800))  # hedef 2000 - 200
        self.assertIn("KOLI", plan)  # stok 0 <= min, tedarikçi yok
        self.assertIn("Tedarikçi tanımlı değil.", plan["KOLI"].notlar)

        siparisler, atlanan = services.onerilerden_siparis_olustur(
            [(self.un, D(1800)), (self.koli, D(100))], self.user
        )
        self.assertEqual(len(siparisler), 1)
        self.assertEqual(atlanan, [self.koli])
        self.assertEqual(siparisler[0].durum, Durum.TASLAK)
        self.assertEqual(siparisler[0].teslim_tarihi, timezone.localdate() + timedelta(days=5))

    def test_acik_siparis_ve_karantina_dikkate_alinir(self):
        sip, satir = self.siparis(20)  # 1000 kg açık
        self.kabul(sip, satir, 10)  # 500 kg karantinada, 500 kg açık
        r = {r.malzeme.kod: r for r in services.ihtiyac_plani(sadece_ihtiyac=False)}["UN"]
        self.assertEqual((r.kullanilabilir, r.karantinada, r.acik_siparis), (D(0), D(500), D(500)))
        self.assertFalse(r.ihtiyac)


class GorunumTestleri(Temel):
    def setUp(self):
        super().setUp()
        call_command("rolleri_olustur", stdout=StringIO())
        self.satinalma = User.objects.create_user("sa", password="x")
        self.satinalma.groups.add(Group.objects.get(name="Satın Alma"))
        self.mudur = User.objects.create_user("mudur", password="x")
        self.mudur.groups.add(Group.objects.get(name="Satın Alma Müdürü"))
        self.depocu = User.objects.create_user("depocu", password="x")
        self.depocu.groups.add(Group.objects.get(name="Depo Sorumlusu"))
        self.kalite = User.objects.create_user("kalite", password="x")
        self.kalite.groups.add(Group.objects.get(name="Kalite Kontrol"))

    def test_uctan_uca_akis(self):
        # 1) Satın alma taslak sipariş açar
        self.client.force_login(self.satinalma)
        r = self.client.post(reverse("hammadde:siparis_ekle"), {
            "tedarikci": self.ted.pk, "siparis_tarihi": "2026-12-01", "teslim_tarihi": "2026-12-05",
            "satirlar-TOTAL_FORMS": "1", "satirlar-INITIAL_FORMS": "0",
            "satirlar-MIN_NUM_FORMS": "1", "satirlar-MAX_NUM_FORMS": "1000",
            "satirlar-0-malzeme": self.un.pk, "satirlar-0-miktar": "10", "satirlar-0-birim": self.cuval.pk,
        })
        sip = SatinAlmaSiparisi.objects.get()
        self.assertRedirects(r, sip.get_absolute_url())
        self.assertEqual(sip.satirlar.get().ana_miktar, D(500))
        # Satın alma onaylayamaz, müdür onaylar
        self.client.post(reverse("hammadde:siparis_islem", args=[sip.pk, "onayla"]))
        sip.refresh_from_db()
        self.assertEqual(sip.durum, Durum.TASLAK)
        self.client.force_login(self.mudur)
        self.client.post(reverse("hammadde:siparis_islem", args=[sip.pk, "onayla"]))
        sip.refresh_from_db()
        self.assertEqual(sip.durum, Durum.ONAYLANDI)

        # 2) Depo mal kabul yapar (form sipariş kalanıyla dolu gelir)
        self.client.force_login(self.depocu)
        url = reverse("hammadde:malkabul_ekle") + f"?siparis={sip.pk}"
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        ilk = r.context["formset"].initial[0]
        self.assertEqual((ilk["miktar"], ilk["birim"]), (D(10), self.cuval.pk))  # sipariş biriminde
        satir = sip.satirlar.get()
        r = self.client.post(url, {
            "siparis": sip.pk, "tarih": "2026-12-03T09:00", "irsaliye_no": "A-1",
            "karantina_depo": self.kar.pk,
            "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "1",
            "form-MIN_NUM_FORMS": "0", "form-MAX_NUM_FORMS": "1000",
            "form-0-siparis_satiri": satir.pk, "form-0-malzeme": self.un.pk, "form-0-miktar": "500",
            "form-0-birim": self.kg.pk, "form-0-parti_no": "UN-77", "form-0-uretim_tarihi": "2026-12-01",
        })
        mk = MalKabul.objects.get()
        self.assertRedirects(r, mk.get_absolute_url())
        ks = mk.satirlar.get()
        # Depocu kalite onayı veremez
        self.assertEqual(self.client.get(reverse("hammadde:kalite_kontrol", args=[ks.pk])).status_code, 403)

        # 3) Kalite onaylar
        self.client.force_login(self.kalite)
        self.assertContains(self.client.get(reverse("hammadde:kalite_bekleyenler")), "UN-77")
        r = self.client.post(reverse("hammadde:kalite_kontrol", args=[ks.pk]), {
            "ambalaj_uygun": "on", "etiket_uygun": "on", "sicaklik_uygun": "on", "duyusal_uygun": "on",
            "belge_uygun": "on", "kabul_miktar": "500", "red_miktar": "0",
        })
        self.assertRedirects(r, mk.get_absolute_url())
        ks.refresh_from_db()
        self.assertEqual(ks.kalite_durumu, KD.ONAYLANDI)
        self.assertEqual(stok.mevcut_miktar(self.un, self.depo, ks.parti), D(500))
        sip.refresh_from_db()
        self.assertEqual(sip.durum, Durum.TAMAMLANDI)

    def test_sayfalar_acilir(self):
        sip, satir = self.siparis()
        mk = self.kabul(sip, satir, 1)
        admin = User.objects.create_superuser("admin", password="x")
        self.client.force_login(admin)
        for url in [
            reverse("hammadde:tedarikci_liste"), reverse("hammadde:tedarikci_ekle"),
            self.ted.get_absolute_url(), reverse("hammadde:tedarikci_duzenle", args=[self.ted.pk]),
            reverse("hammadde:siparis_liste"), reverse("hammadde:siparis_ekle"), sip.get_absolute_url(),
            reverse("hammadde:malkabul_liste"), reverse("hammadde:malkabul_ekle"), mk.get_absolute_url(),
            reverse("hammadde:kalite_bekleyenler"),
            reverse("hammadde:kalite_kontrol", args=[mk.satirlar.get().pk]),
            reverse("hammadde:ihtiyac_plani"), reverse("hammadde:ihtiyac_plani") + "?tumu=1",
            reverse("stok:malzeme_ekle"), reverse("stok:malzeme_duzenle", args=[self.un.pk]),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_ihtiyac_planindan_siparis(self):
        TedarikciMalzeme.objects.create(tedarikci=self.ted, malzeme=self.un, tercihli=True)
        self.client.force_login(self.satinalma)
        r = self.client.post(reverse("hammadde:ihtiyac_plani"), {"sec": [self.un.pk], f"miktar_{self.un.pk}": "1500,5"})
        self.assertRedirects(r, reverse("hammadde:siparis_liste"))
        self.assertEqual(SiparisSatiri.objects.get().miktar, D("1500.5"))

    def test_malzeme_formu_birim_donusumu(self):
        admin = User.objects.create_superuser("admin", password="x")
        self.client.force_login(admin)
        r = self.client.post(reverse("stok:malzeme_ekle"), {
            "kod": "BSK", "ad": "Bisküvi", "tip": "MAMUL", "birim": self.adet.pk, "min_stok": "0",
            "parti_takibi": "on", "aktif": "on",
            "birimler-TOTAL_FORMS": "2", "birimler-INITIAL_FORMS": "0",
            "birimler-MIN_NUM_FORMS": "0", "birimler-MAX_NUM_FORMS": "1000",
            "birimler-0-birim": Birim.objects.get(kod="KOLI").pk, "birimler-0-katsayi": "24",
            "birimler-1-birim": self.adet.pk, "birimler-1-katsayi": "1",
        })
        self.assertEqual(r.status_code, 200)  # ana birim dönüşüm olarak eklenemez
        self.assertContains(r, "Ana birim dönüşüm olarak eklenemez")
        self.assertFalse(Malzeme.objects.filter(kod="BSK").exists())

    def test_stok_hareketi_alternatif_birimle(self):
        self.client.force_login(self.depocu)
        r = self.client.post(reverse("stok:hareket_ekle", args=["GIRIS"]), {
            "tarih": "2026-12-01T10:00", "malzeme": self.un.pk, "hedef_depo": self.depo.pk,
            "parti_no": "C1", "miktar": "4", "birim": self.cuval.pk,
        })
        self.assertRedirects(r, reverse("stok:hareket_liste"))
        self.assertEqual(StokHareketi.objects.get().miktar, D(200))
        r = self.client.post(reverse("stok:hareket_ekle", args=["GIRIS"]), {
            "tarih": "2026-12-01T10:00", "malzeme": self.un.pk, "hedef_depo": self.depo.pk,
            "parti_no": "C1", "miktar": "4", "birim": self.adet.pk,
        })
        self.assertContains(r, "birimi tanımlı değil")
        api = self.client.get(reverse("stok:api_partiler"), {"malzeme": self.un.pk}).json()
        self.assertEqual([b["kod"] for b in api["birimler"]], ["KG", "CUVAL"])
