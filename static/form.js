// Medium dropdown: the text box shows only when "Other" is picked.
document.querySelectorAll("[data-other]").forEach(function (wrap) {
  var sel = wrap.querySelector("select"), box = wrap.querySelector("input");
  function sync() { box.hidden = sel.value !== "other"; if (!box.hidden && !box.value) box.focus(); }
  sel.addEventListener("change", sync);
  box.hidden = sel.value !== "other";
});
// Reading a photo takes a few seconds: say so on the button, and stop double sends.
document.querySelectorAll("button[data-busy]").forEach(function (btn) {
  btn.form.addEventListener("submit", function () {
    setTimeout(function () { btn.disabled = true; btn.textContent = btn.dataset.busy; }, 0);
  });
});
