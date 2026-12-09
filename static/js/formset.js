// Django formset'lerine "Satır ekle" desteği
document.addEventListener("click", function (e) {
  const btn = e.target.closest(".satir-ekle");
  if (!btn) return;
  const prefix = btn.dataset.prefix;
  const toplam = document.getElementById("id_" + prefix + "-TOTAL_FORMS");
  const sablon = document.getElementById("bos-" + prefix);
  const tablo = document.querySelector('.formset-tablo[data-prefix="' + prefix + '"] tbody');
  const i = parseInt(toplam.value, 10);
  tablo.insertAdjacentHTML("beforeend", sablon.innerHTML.replace(/__prefix__/g, i));
  toplam.value = i + 1;
});
