// LawHa's opening card: a frame draws itself, the name appears with a one-line label.
// Shown once per visit (per browser tab session). Tap or press any key to skip.
// Made by this script, so if scripts are off there is simply no opening card.
(function () {
  try { if (sessionStorage.getItem("lawha-intro")) return; sessionStorage.setItem("lawha-intro", "1"); } catch (e) { return; }
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var el = document.createElement("div");
  el.className = "intro" + (calm ? " calm" : "");
  el.setAttribute("role", "presentation");
  el.innerHTML =
    '<div class="intro-frame">' +
      '<svg viewBox="0 0 300 380" aria-hidden="true"><rect class="intro-line" x="6" y="6" width="288" height="368"/></svg>' +
      '<div class="intro-name">LawHa</div>' +
      '<div class="intro-ar" lang="ar" dir="rtl">لوحة</div>' +
    '</div>' +
    '<div class="intro-label"><b>LawHa</b>, from the Arabic for a painting<br>' +
      '<span>A home for the art you own, and the art you’ll love next.</span></div>';
  function go() {
    if (!el.parentNode) return;
    el.classList.add("out");
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 600);
  }
  function start() {
    document.body.appendChild(el);
    el.addEventListener("click", go);
    document.addEventListener("keydown", go, { once: true });
    setTimeout(go, calm ? 1400 : 2600);
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
