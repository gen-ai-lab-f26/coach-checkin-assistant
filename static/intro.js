// LawHa's loading screen: a picture swings onto a nail, then the name and a one-line label.
// It stays up while the page, its photos and the font load in, then fades away:
// at least 2.2 s (so the little animation finishes), at most 8 s (so it can never get stuck).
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
    var minDone = false, loaded = false;
    function maybe() { if (minDone && loaded) go(); }
    setTimeout(function () { minDone = true; maybe(); }, calm ? 800 : 2200);
    function ready() {
      var fonts = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
      fonts.then(function () { loaded = true; maybe(); }, function () { loaded = true; maybe(); });
    }
    if (document.readyState === "complete") ready(); else window.addEventListener("load", ready);
    setTimeout(go, 8000);
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
