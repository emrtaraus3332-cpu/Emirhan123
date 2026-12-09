# Gıda ERP

Gıda üretim firması için planlama uygulaması: depo/stok, hammadde, üretim,
araç sevkiyat planlaması ve yetkili kullanıcılara açık bütçe ekranı.
Geliştirme modül modül ilerler.

## Yol haritası

| # | Modül | Durum |
|---|-------|-------|
| 1 | **Depo & Stok**: depolar, malzeme kartları, parti/lot ve SKT takibi, giriş/çıkış/transfer/fire/sayım, raporlar | ✅ İlk sürüm |
| 2 | **Hammadde**: tedarikçiler, satın alma talebi/siparişi, mal kabul ve kalite kontrol (karantina → onay) | ⏳ |
| 3 | **Üretim**: reçete (ürün ağacı), üretim emri, hammadde tüketimi (FEFO), mamul girişi, fire | ⏳ |
| 4 | **Sevkiyat**: araçlar, şoförler, müşteri siparişleri, rota/yükleme planı, irsaliye | ⏳ |
| 5 | **Bütçe**: yalnızca `core.butce_erisim` yetkili kullanıcılar (altyapısı hazır) | ⏳ |

## Stok modülü özeti

- **Depo tipleri**: hammadde, mamul, ambalaj, soğuk (+), donuk (−), karantina; sıcaklık aralığı.
- **Malzeme kartı**: hammadde / yarı mamul / mamul / ambalaj / yardımcı; birim, kategori,
  kritik stok seviyesi, raf ömrü, saklama koşulu, alerjen bilgisi.
- **Parti/Lot takibi**: gıda izlenebilirliği için her giriş bir partiye bağlanır.
  SKT girilmezse üretim tarihi + raf ömründen hesaplanır.
- **Hareketler** değiştirilemez bir defter olarak tutulur (kim, ne zaman, hangi belge).
  Hata düzeltmesi ters hareket veya sayım ile yapılır. Stok eksiye düşemez.
- **FEFO**: çıkış ve transferde, son kullanma tarihi en yakın parti önerilir.
- **Sayım**: sayılan miktar girilir, fark otomatik "sayım fazlası/eksiği" hareketi olur.
- **Raporlar**: stok durumu (Excel/CSV aktarım), SKT yaklaşanlar, kritik stok, panel.

## Roller

`python manage.py rolleri_olustur` şu grupları oluşturur; kullanıcılar yönetim
panelinden (`/admin`) gruplara atanır:

| Rol | Yetki |
|-----|-------|
| Yönetici | Stok tam yetki + bütçe |
| Depo Sorumlusu | Stok tam yetki |
| Üretim Planlama | Stok görüntüleme + hareket girişi |
| Sevkiyat Planlama | Stok görüntüleme |
| Bütçe Kullanıcısı | Bütçe ekranı + stok görüntüleme |
| Salt Okuma | Stok görüntüleme |

## Kurulum

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py rolleri_olustur
.venv/bin/python manage.py ornek_veri        # isteğe bağlı deneme verisi
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

Tarayıcıda http://localhost:8000 açılır. Testler: `.venv/bin/python manage.py test`

Canlı kullanım için `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`
ortam değişkenleri ayarlanmalı ve SQLite yerine PostgreSQL kullanılmalıdır.
Arayüz kütüphaneleri (Bootstrap) projeye dahildir; internet bağlantısı gerekmez.
