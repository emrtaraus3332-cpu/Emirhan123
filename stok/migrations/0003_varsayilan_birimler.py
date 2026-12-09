from django.db import migrations

BIRIMLER = [
    ("KG", "Kilogram"),
    ("GR", "Gram"),
    ("LT", "Litre"),
    ("ADET", "Adet"),
    ("KOLI", "Koli"),
    ("PAKET", "Paket"),
    ("CUVAL", "Çuval"),
    ("PALET", "Palet"),
]


def ekle(apps, schema_editor):
    Birim = apps.get_model("stok", "Birim")
    for kod, ad in BIRIMLER:
        Birim.objects.get_or_create(kod=kod, defaults={"ad": ad})


class Migration(migrations.Migration):
    dependencies = [("stok", "0002_malzeme_giris_kontrolu_malzeme_hedef_stok_and_more")]

    operations = [migrations.RunPython(ekle, migrations.RunPython.noop)]
