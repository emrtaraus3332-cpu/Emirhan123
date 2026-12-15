"""Türkçe sayı biçimi: binlik ayırıcı nokta, ondalık virgül (42.001,9).

Django'nun `floatformat|intcomma` zinciri Türkçe yerelde ondalıklı sayıları bozar
(42001.9 -> "42,001,900"); bu yüzden tüm miktar ve tutarlar bu filtreyle gösterilir.
Ayarlarda yerleşik (builtin) olarak tanımlıdır, {% load %} gerekmez.

    {{ miktar|sayi }}      -> en fazla 3 ondalık, gereksiz sıfırlar atılır
    {{ fiyat|sayi:"-4" }}  -> en fazla 4 ondalık
    {{ tutar|sayi:2 }}     -> her zaman 2 ondalık
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def sayi(deger, basamak=-3):
    if deger is None or deger == "":
        return ""
    try:
        d = Decimal(str(deger))
        n = int(basamak)
    except (InvalidOperation, ValueError, TypeError):
        return deger
    hane = abs(n)
    d = d.quantize(Decimal(1).scaleb(-hane), rounding=ROUND_HALF_UP)
    metin = f"{d:,.{hane}f}"
    if n < 0 and "." in metin:
        metin = metin.rstrip("0").rstrip(".")
    if metin in ("-0", ""):
        metin = "0"
    return metin.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
