# Gıda ERP

Gıda üretim firması için planlama uygulaması: depo/stok, hammadde, üretim,
araç sevkiyat planlaması ve yetkili kullanıcılara açık bütçe ekranı.
Geliştirme modül modül ilerler.

## Yol haritası

| # | Modül | Durum |
|---|-------|-------|
| 1 | **Depo & Stok**: depolar, malzeme kartları, parti/lot ve SKT takibi, giriş/çıkış/transfer/fire/sayım, raporlar | ✅ İlk sürüm |
| 2 | **Hammadde**: tedarikçiler, satın alma siparişi, mal kabul, giriş kalite kontrolü, ihtiyaç planı | ✅ İlk sürüm |
| 3 | **Üretim**: reçete (ürün ağacı), üretim emri, hammadde tüketimi (FEFO), mamul girişi, fire | ⏳ |
| 4 | **Sevkiyat**: araçlar, şoförler, müşteri siparişleri, rota/yükleme planı, irsaliye | ⏳ |
| 5 | **Bütçe**: yalnızca `core.butce_erisim` yetkili kullanıcılar (altyapısı hazır) | ⏳ |

## Stok modülü özeti

- **Depo tipleri**: hammadde, mamul, ambalaj, soğuk (+), donuk (−), karantina; sıcaklık aralığı.
- **Malzeme kartı**: hammadde / yarı mamul / mamul / ambalaj / yardımcı; kategori,
  kritik ve hedef stok seviyesi, raf ömrü, saklama koşulu, alerjen bilgisi, varsayılan depo.
- **Çoklu birim**: stok ana birimde (kg, adet...) tutulur; koli, çuval, palet gibi birimler
  malzeme kartında dönüşüm olarak tanımlanır (örn. 1 KOLI = 24 ADET). Giriş/çıkış, sayım,
  sipariş ve mal kabulde istenen birim seçilir, sistem ana birime çevirir.
- **Parti/Lot takibi**: gıda izlenebilirliği için her giriş bir partiye bağlanır.
  SKT girilmezse üretim tarihi + raf ömründen hesaplanır.
- **Hareketler** değiştirilemez bir defter olarak tutulur (kim, ne zaman, hangi belge).
  Hata düzeltmesi ters hareket veya sayım ile yapılır. Stok eksiye düşemez.
- **FEFO**: çıkış ve transferde, son kullanma tarihi en yakın parti önerilir.
- **Sayım**: sayılan miktar girilir, fark otomatik "sayım fazlası/eksiği" hareketi olur.
- **Raporlar**: stok durumu (Excel/CSV aktarım), SKT yaklaşanlar, kritik stok, panel.

## Hammadde modülü özeti

Akış: **İhtiyaç planı → Satın alma siparişi (taslak → onay) → Mal kabul (karantina) → Kalite kontrol → Depo**

- **Tedarikçiler**: onaylı tedarikçi listesi (onaysız tedarikçinin siparişi onaylanamaz), sertifikalar,
  son denetim tarihi; tedarik edilen malzemeler, tedarik süresi, son fiyat, tercihli tedarikçi.
- **Satın alma siparişi**: taslak olarak açılır, `Satın Alma Müdürü` onaylar. Teslimatlara göre
  durumu otomatik güncellenir (kısmi / tamamlandı); gecikenler işaretlenir.
- **Mal kabul**: siparişe bağlı (kalan miktarlarla dolu gelir) veya siparişsiz. İrsaliye, araç plakası
  ve kasa sıcaklığı kaydedilir. Tedarikçi lot numarası parti olarak açılır; SKT'si geçmiş ürün kabul edilmez.
  Kalite kontrolü gereken malzemeler **karantina** deposuna, diğerleri doğrudan hedef depoya girer.
- **Giriş kalite kontrolü**: ambalaj, etiket, sıcaklık, duyusal ve belge kontrolleri; kabul edilen
  miktar hedef depoya aktarılır, reddedilen **tedarikçiye iade** (siparişten tekrar beklenir) veya
  **imha** edilir. Uygunsuz madde varken kabul yapılamaz. Kalan raf ömrü yüzdesi gösterilir.
- **İhtiyaç planı**: kullanılabilir stok + karantinada bekleyen + açık sipariş, minimum seviyenin altındaysa
  hedef stoka tamamlayacak miktar önerilir; seçilenlerden tercihli tedarikçiye göre taslak siparişler oluşturulur.

## Roller

`python manage.py rolleri_olustur` şu grupları oluşturur; kullanıcılar yönetim
panelinden (`/admin`) gruplara atanır:

| Rol | Yetki |
|-----|-------|
| Yönetici | Tüm modüller, sipariş ve kalite onayı, bütçe |
| Depo Sorumlusu | Stok tam yetki, mal kabul |
| Satın Alma | Tedarikçi ve sipariş (taslak) |
| Satın Alma Müdürü | Satın Alma + sipariş onayı |
| Kalite Kontrol | Giriş kalite kontrolü (onay / red) |
| Üretim Planlama | Stok görüntüleme + hareket girişi |
| Sevkiyat Planlama | Stok görüntüleme |
| Bütçe Kullanıcısı | Bütçe ekranı + stok görüntüleme |
| Salt Okuma | Stok ve hammadde görüntüleme |

## Kurulum

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py rolleri_olustur
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py ornek_veri        # isteğe bağlı deneme verisi
.venv/bin/python manage.py runserver
```

Tarayıcıda http://localhost:8000 açılır. Testler: `.venv/bin/python manage.py test`

Mevcut malzeme, depo ve ürün kodu listelerinin içe aktarımı ileriki bir adımda eklenecektir.

Canlı kullanım için `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`
ortam değişkenleri ayarlanmalı ve SQLite yerine PostgreSQL kullanılmalıdır.
Arayüz kütüphaneleri (Bootstrap) projeye dahildir; internet bağlantısı gerekmez.
