def _menu(user):
    """Kenar menüsü: (modül, alt menü). Görünürlük kullanıcının izinlerine göre belirlenir."""
    p = user.has_perm
    return [
        {
            "ad": "Depo & Stok", "ikon": "box-seam", "url": "stok:stok_durumu",
            "goster": p("stok.view_stokbakiye"),
            "alt": [
                ("Stok durumu", "stok:stok_durumu", True),
                ("Ürün kaydı", "stok:urun_kayit", p("stok.add_malzeme")),
                ("Hareketler", "stok:hareket_liste", p("stok.view_stokhareketi")),
                ("Malzemeler", "stok:malzeme_liste", p("stok.view_malzeme")),
                ("Excel'den aktar", "stok:excel_aktar", p("stok.add_malzeme")),
                ("Depolar", "stok:depo_liste", p("stok.view_depo")),
                ("Sayım", "stok:sayim", p("stok.add_stokhareketi")),
                ("SKT raporu", "stok:skt_raporu", True),
                ("Kritik stok", "stok:kritik_stok", True),
            ],
        },
        {
            "ad": "Hammadde", "ikon": "basket", "url": "hammadde:ihtiyac_plani",
            "goster": p("hammadde.view_satinalmasiparisi") or p("hammadde.view_malkabul"),
            "alt": [
                ("İhtiyaç planı", "hammadde:ihtiyac_plani", p("hammadde.view_satinalmasiparisi")),
                ("Satın alma siparişleri", "hammadde:siparis_liste", p("hammadde.view_satinalmasiparisi")),
                ("Mal kabul", "hammadde:malkabul_liste", p("hammadde.view_malkabul")),
                ("Kalite onayı bekleyen", "hammadde:kalite_bekleyenler", p("hammadde.view_malkabul")),
                ("Tedarikçiler", "hammadde:tedarikci_liste", p("hammadde.view_tedarikci")),
            ],
        },
        {"ad": "Üretim", "ikon": "gear-wide-connected", "yakinda": True, "goster": True},
        {
            "ad": "Sevkiyat / Yükleme", "ikon": "truck", "url": "sevkiyat:gunluk_rapor",
            "goster": p("sevkiyat.view_yukleme") or p("sevkiyat.view_arac"),
            "alt": [
                ("Günlük yükleme raporu", "sevkiyat:gunluk_rapor", p("sevkiyat.view_yukleme")),
                ("Yeni yükleme", "sevkiyat:yukleme_ekle", p("sevkiyat.add_yukleme")),
                ("Yüklemeler", "sevkiyat:yukleme_liste", p("sevkiyat.view_yukleme")),
                ("Dönem özeti", "sevkiyat:donem_ozeti", p("sevkiyat.view_yukleme")),
                ("Araçlar", "sevkiyat:arac_liste", p("sevkiyat.view_arac")),
            ],
        },
        {"ad": "Bütçe", "ikon": "cash-coin", "yakinda": True, "goster": p("core.butce_erisim")},
    ]


def moduller(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    sonuc = []
    for m in _menu(user):
        if not m["goster"]:
            continue
        m["alt"] = [(ad, url) for ad, url, izin in m.get("alt", []) if izin]
        if m["alt"]:
            m["url"] = m["alt"][0][1]  # modül başlığı, erişilebilen ilk sayfaya gider
        sonuc.append(m)
    return {"moduller": sonuc}
