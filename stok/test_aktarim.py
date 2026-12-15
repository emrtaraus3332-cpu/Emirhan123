from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from . import ice_aktarma, services
from .models import Birim, Depo, Malzeme, StokHareketi


def excel(satirlar, baslik=("STOK_KODU", "STOK_ADI", "MIKTAR", "BIRIM")):
    wb = Workbook()
    ws = wb.active
    ws.append(baslik)
    for s in satirlar:
        ws.append(s)
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


ORNEK = [
    ("T002", "99 EO KAPAK", 42001.9, "ADET"),
    ("H-BKLYT-0002", "BEYAZ FASULYE", 39876.44, "KG"),
    ("TK05-07", "73 1/4 KUTU BARBUNYA PİLAKİ", 1362, "AD"),
    ("PLT 001-01", "PALET", 14, "AD"),
    ("PLASTİK AMB-20", "ALT FOLYO", 6439.12792, "KG"),
]


class ExcelAktarimTestleri(TestCase):
    def setUp(self):
        self.depo = Depo.objects.create(kod="ANA", ad="Ana depo")

    def test_okuma_ve_tip_tahmini(self):
        satirlar = ice_aktarma.excel_oku(excel(ORNEK))
        self.assertEqual(len(satirlar), 5)
        tipler = {s.kod: s.tip for s in satirlar}
        self.assertEqual(tipler["T002"], Malzeme.Tip.AMBALAJ)
        self.assertEqual(tipler["H-BKLYT-0002"], Malzeme.Tip.HAMMADDE)
        self.assertEqual(tipler["TK05-07"], Malzeme.Tip.AMBALAJ)
        self.assertEqual(tipler["PLT 001-01"], Malzeme.Tip.YARDIMCI)
        self.assertEqual(tipler["PLASTİK AMB-20"], Malzeme.Tip.AMBALAJ)
        self.assertEqual({s.birim for s in satirlar}, {"ADET", "KG"})
        self.assertTrue(all(s.durum == "YENI" for s in satirlar))
        self.assertEqual(satirlar[4].miktar, "6439.128")

    def test_hatali_satirlar_isaretlenir(self):
        satirlar = ice_aktarma.excel_oku(excel([
            ("A1", "Ürün", 5, "AD"), ("A1", "Tekrar", 1, "AD"), ("", "Kodsuz", 1, "AD"),
            ("A2", "Negatif", -3, "KG"), ("A3", "Yazı", "abc", "KG"),
        ]))
        self.assertEqual([s.durum for s in satirlar], ["YENI", "HATA", "HATA", "HATA", "HATA"])

    def test_aktarim_ve_tekrar_aktarimda_cift_giris_olmaz(self):
        satirlar = ice_aktarma.excel_oku(excel(ORNEK))
        sonuc = ice_aktarma.ice_aktar(satirlar, depo=self.depo, stok_aktar=True)
        self.assertEqual(sonuc.yeni, 5)
        self.assertEqual(sonuc.stok_giris, 5)
        fasulye = Malzeme.objects.get(kod="H-BKLYT-0002")
        self.assertTrue(fasulye.parti_takibi)  # hammadde parti takipli açılır
        self.assertEqual(fasulye.toplam_stok, Decimal("39876.44"))
        kapak = Malzeme.objects.get(kod="T002")
        self.assertFalse(kapak.parti_takibi)
        self.assertEqual(kapak.birim.kod, "ADET")
        self.assertEqual(Malzeme.objects.get(kod="TK05-07").birim.kod, "ADET")

        # Aynı dosya tekrar: stok değişmez
        sonuc = ice_aktarma.ice_aktar(ice_aktarma.excel_oku(excel(ORNEK)), depo=self.depo, stok_aktar=True)
        self.assertEqual((sonuc.yeni, sonuc.stok_giris, sonuc.degismeyen_stok), (0, 0, 5))
        self.assertEqual(StokHareketi.objects.count(), 5)

        # Miktar değişmiş dosya: fark kadar sayım düzeltmesi
        yeni = [("T002", "99 EO KAPAK", 40000, "ADET")]
        sonuc = ice_aktarma.ice_aktar(ice_aktarma.excel_oku(excel(yeni)), depo=self.depo, stok_aktar=True)
        self.assertEqual(sonuc.stok_duzeltme, 1)
        self.assertEqual(Malzeme.objects.get(kod="T002").toplam_stok, Decimal("40000"))

    def test_sadece_kart(self):
        ice_aktarma.ice_aktar(ice_aktarma.excel_oku(excel(ORNEK)), stok_aktar=False)
        self.assertEqual(Malzeme.objects.count(), 5)
        self.assertEqual(StokHareketi.objects.count(), 0)

    def test_birim_uyusmazligi_uyari_verir(self):
        Malzeme.objects.create(kod="X1", ad="X", tip="AMBALAJ", birim=Birim.objects.get(kod="KG"), parti_takibi=False)
        sonuc = ice_aktarma.ice_aktar(
            ice_aktarma.excel_oku(excel([("X1", "X", 5, "AD")])), depo=self.depo, stok_aktar=True
        )
        self.assertEqual(len(sonuc.hatalar), 1)
        self.assertEqual(StokHareketi.objects.count(), 0)

    def test_ekran_onizleme_ve_onay(self):
        u = User.objects.create_superuser("admin", password="x")
        self.client.force_login(u)
        dosya = SimpleUploadedFile("stok.xlsx", excel(ORNEK).read())
        r = self.client.post(reverse("stok:excel_aktar"), {"dosya": dosya})
        self.assertContains(r, "BEYAZ FASULYE")
        self.assertEqual(Malzeme.objects.count(), 0)  # önizlemede kayıt yok
        r = self.client.post(
            reverse("stok:excel_aktar"), {"onayla": "1", "stok_aktar": "on", "depo": self.depo.pk}
        )
        self.assertRedirects(r, reverse("stok:malzeme_liste"))
        self.assertEqual(Malzeme.objects.count(), 5)
        self.assertEqual(StokHareketi.objects.count(), 5)


class UrunKayitTestleri(TestCase):
    def setUp(self):
        self.depo = Depo.objects.create(kod="ANA", ad="Ana depo")
        self.client.force_login(User.objects.create_superuser("admin", password="x"))
        self.adet = Birim.objects.get(kod="ADET")

    def veri(self, **ek):
        d = {"kod": "M-001", "ad": "1/2 Kutu Nohut", "tip": "MAMUL", "birim": self.adet.pk, "min_stok": "0"}
        d.update(ek)
        return d

    def test_sadece_kart(self):
        r = self.client.post(reverse("stok:urun_kayit"), self.veri())
        m = Malzeme.objects.get(kod="M-001")
        self.assertRedirects(r, m.get_absolute_url())
        self.assertEqual(m.toplam_stok, 0)

    def test_kart_ve_stok_girisi(self):
        self.client.post(reverse("stok:urun_kayit"), self.veri(giris_miktar="500", giris_depo=self.depo.pk))
        m = Malzeme.objects.get(kod="M-001")
        self.assertEqual(services.mevcut_miktar(m, self.depo), Decimal("500"))
        self.assertEqual(m.varsayilan_depo, self.depo)

    def test_partili_urun_parti_no_ister(self):
        r = self.client.post(reverse("stok:urun_kayit"), self.veri(
            parti_takibi="on", giris_miktar="10", giris_depo=self.depo.pk))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Malzeme.objects.exists())
        self.client.post(reverse("stok:urun_kayit"), self.veri(
            parti_takibi="on", giris_miktar="10", giris_depo=self.depo.pk, parti_no="L1"))
        m = Malzeme.objects.get(kod="M-001")
        self.assertEqual(m.partiler.get().parti_no, "L1")
        self.assertEqual(m.toplam_stok, Decimal("10"))

    def test_ayni_kod_reddedilir(self):
        self.client.post(reverse("stok:urun_kayit"), self.veri())
        r = self.client.post(reverse("stok:urun_kayit"), self.veri())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Malzeme.objects.count(), 1)
