// LawHa's loading screen: the name, a thin line and one sentence on paper, fading in.
// It stays 2 s, or longer if the page, its photos and the font are still loading, then fades away.
// It never stays more than 6 s, so it can't get stuck.
// Shown once per visit (per browser tab session). Tap or press any key to skip.
// Made by this script, so if scripts are off there is simply no opening card.
(function () {
  try { if (sessionStorage.getItem("lawha-intro")) return; sessionStorage.setItem("lawha-intro", "1"); } catch (e) { return; }
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var el = document.createElement("div");
  el.className = "intro" + (calm ? " calm" : "");
  el.setAttribute("role", "presentation");
  el.innerHTML =
    '<div class="intro-name">LawHa</div>' +
    '<div class="intro-ar" lang="ar" dir="rtl">لوحة</div>' +
    '<div class="intro-rule"></div>' +
    '<div class="intro-line">A home for the art you own, and the art you\u2019ll love next.</div>';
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
    setTimeout(function () { minDone = true; maybe(); }, 2000);
    function ready() {
      var fonts = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
      fonts.then(function () { loaded = true; maybe(); }, function () { loaded = true; maybe(); });
    }
    if (document.readyState === "complete") ready(); else window.addEventListener("load", ready);
    setTimeout(go, 6000);
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);
})();
