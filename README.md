# YURT ERP

Gıda üretim firması için planlama uygulaması: depo/stok, hammadde, üretim,
araç sevkiyat planlaması ve yetkili kullanıcılara açık bütçe ekranı.
Geliştirme modül modül ilerler.

## Yol haritası

| # | Modül | Durum |
|---|-------|-------|
| 1 | **Depo & Stok**: depolar, malzeme kartları, parti/lot ve SKT takibi, giriş/çıkış/transfer/fire/sayım, raporlar | ✅ İlk sürüm |
| 2 | **Hammadde**: tedarikçiler, satın alma siparişi, mal kabul, giriş kalite kontrolü, ihtiyaç planı | ✅ İlk sürüm |
| 3 | **Üretim**: reçete (ürün ağacı), üretim emri, hammadde tüketimi (FEFO), mamul girişi, fire | ⏳ |
| 4 | **Sevkiyat / Araç yükleme**: araçlar, günlük araç yüklemeleri, günlük ve dönemsel yükleme raporları | ✅ İlk sürüm |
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

### Ürün kaydı ve Excel'den aktarım

- **Ürün kaydı** (`Depo & Stok → Ürün kaydı`): yeni ürünün stok kartı ve (isteğe bağlı) ilk stok girişi tek ekranda.
  Koli/palet dönüşümleri gibi ayrıntılar sonra kart düzenlenerek eklenir.
- **Excel'den aktar** (`Depo & Stok → Excel'den aktar`): `STOK_KODU, STOK_ADI, MIKTAR, BIRIM` sütunlu .xlsx dosyası.
  Önce önizleme gösterilir (yeni / mevcut / hatalı satırlar), onaydan sonra kaydedilir.
  - Olmayan kartlar açılır, var olanın adı güncellenir. Birimler: `AD` → `ADET`.
  - Tip stok kodundan tahmin edilir: `H…` hammadde; `TK, TV, T001, KK, PLASTİK…` ambalaj; `PLT, P-…` yardımcı malzeme.
    Hammadde kartları parti takipli açılır; açılış stoğu `ACILIS` partisine girer.
  - "Miktarları stok olarak aktar" seçilirse depodaki stok Excel'deki miktara **getirilir**: stok yoksa açılış girişi,
    varsa fark kadar sayım düzeltmesi yapılır. Aynı dosya tekrar yüklenirse stok iki kez girilmez.
  - Komut satırından: `python manage.py excel_aktar dosya.xlsx --depo ANA` (`--sadece-kart` ile stoksuz).

## Sevkiyat / Araç yükleme modülü özeti

Akış: **Yükleme fişi (taslak / planlandı) → Yüklendi (onay: ürünler çıkış deposundan stoktan düşer)**

- **Araçlar**: plaka, tip (tır, kamyon, frigorifik...), şoför, nakliye firması, palet/kg kapasitesi.
- **Yükleme fişi**: tarih, araç, şoför, müşteri/varış yeri, irsaliye no, çıkış deposu ve araca konan ürünler
  (miktar, birim — koli girilirse ana birime çevrilir —, palet sayısı, parti). Satır seçilince depodaki mevcut stok görünür.
  Parti boş bırakılırsa **FEFO** ile SKT'si en yakın partilerden otomatik düşülür (gerekirse birden fazla partiye bölünür).
  Yetersiz stokta hiçbir satır düşülmez. Onaylanan fiş değiştirilemez; **iptal** edilirse ürünler ters hareketle depoya geri girer.
  Fiş yazdırılabilir yükleme listesi olarak çıktı alınır (teslim eden / teslim alan imza alanlarıyla).
- **Günlük yükleme raporu**: seçilen günde kaç araç, kaç sefer, kaç palet yüklendi; **gün içinde yüklenen ürün toplamları**
  ve **araç bazında her aracın içine ne konduğu** (parti, palet, araç doluluk yüzdesi). Önceki/sonraki gün gezinme, planlananları
  gösterme, Excel (CSV) çıktısı.
- **Dönem özeti**: tarih aralığında günlere göre araç/sefer/palet/miktar ve ürünlere göre toplamlar, CSV çıktısı.
- Yükleme onayı `sevkiyat.yukleme_onayla` izni ister (Depo Sorumlusu, Sevkiyat Planlama, Yönetici).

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
| Depo Sorumlusu | Stok tam yetki, mal kabul, araç yükleme + onay |
| Satın Alma | Tedarikçi ve sipariş (taslak) |
| Satın Alma Müdürü | Satın Alma + sipariş onayı |
| Kalite Kontrol | Giriş kalite kontrolü (onay / red) |
| Üretim Planlama | Stok görüntüleme + hareket girişi |
| Sevkiyat Planlama | Stok görüntüleme, araç ve yükleme tam yetki + onay |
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

Mevcut stok listesi için: önce bir depo tanımlayın (`Depo & Stok → Depolar`), sonra
`Depo & Stok → Excel'den aktar` ekranını veya `excel_aktar` komutunu kullanın.

Canlı kullanım için `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`
ortam değişkenleri ayarlanmalı ve SQLite yerine PostgreSQL kullanılmalıdır.
Arayüz kütüphaneleri (Bootstrap) projeye dahildir; internet bağlantısı gerekmez.
