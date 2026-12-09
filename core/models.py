from django.db import models


class ModulYetkisi(models.Model):
    """Tablosu olmayan, yalnızca modül düzeyi izinleri taşıyan model.

    Bütçe gibi hassas ekranlara erişim bu izinlerle verilir.
    """

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("butce_erisim", "Bütçe ekranına erişebilir"),
            ("butce_duzenle", "Bütçe verilerini düzenleyebilir"),
        ]
