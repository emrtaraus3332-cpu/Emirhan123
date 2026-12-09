def moduller(request):
    """Kenar menüsündeki modüller; ileride eklenecekler 'yakinda' olarak işaretli."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    moduller = [
        {"ad": "Depo & Stok", "ikon": "box-seam", "url": "stok:stok_durumu",
         "aktif": user.has_perm("stok.view_stokbakiye"), "yakinda": False},
        {"ad": "Hammadde", "ikon": "basket", "yakinda": True, "aktif": True},
        {"ad": "Üretim", "ikon": "gear-wide-connected", "yakinda": True, "aktif": True},
        {"ad": "Sevkiyat", "ikon": "truck", "yakinda": True, "aktif": True},
        {"ad": "Bütçe", "ikon": "cash-coin", "yakinda": True,
         "aktif": user.has_perm("core.butce_erisim")},
    ]
    return {"moduller": [m for m in moduller if m["aktif"]]}
