// "See it up close": tap a photo to open the full-size picture. Pinch or scroll to zoom,
// drag to move, double-tap to zoom in or out, Esc or the close button to leave.
// The full photo only loads when you open it, so pages stay quick.
(function () {
  var box, img, note, s = 1, x = 0, y = 0, pts = {}, start = null, lastTap = 0;
  function apply() { img.style.transform = "translate(" + x + "px," + y + "px) scale(" + s + ")"; }
  function clamp() { s = Math.min(8, Math.max(1, s)); if (s === 1) { x = 0; y = 0; } }
  function close() { box.hidden = true; img.removeAttribute("src"); document.body.style.overflow = ""; }
  function build() {
    box = document.createElement("div");
    box.className = "zoom-box"; box.hidden = true;
    box.setAttribute("role", "dialog"); box.setAttribute("aria-label", "Photo, up close");
    box.innerHTML = '<button type="button" class="zoom-close" aria-label="Close">×</button>' +
      '<img alt=""><p class="zoom-note">Loading the full photo…</p>';
    document.body.appendChild(box);
    img = box.querySelector("img"); note = box.querySelector(".zoom-note");
    box.querySelector(".zoom-close").addEventListener("click", close);
    img.addEventListener("load", function () { note.textContent = "Pinch or scroll to zoom, drag to move"; });
    box.addEventListener("wheel", function (e) {
      e.preventDefault();
      var k = e.deltaY < 0 ? 1.15 : 1 / 1.15, r = img.getBoundingClientRect();
      var cx = e.clientX - (r.left + r.width / 2), cy = e.clientY - (r.top + r.height / 2);
      var old = s; s *= k; clamp(); k = s / old;
      x -= cx * (k - 1); y -= cy * (k - 1); apply();
    }, {passive: false});
    box.addEventListener("pointerdown", function (e) {
      if (e.target.closest(".zoom-close")) return;
      box.setPointerCapture(e.pointerId);
      pts[e.pointerId] = {x: e.clientX, y: e.clientY};
      var ids = Object.keys(pts);
      if (ids.length === 2) {
        var a = pts[ids[0]], b = pts[ids[1]];
        start = {d: Math.hypot(a.x - b.x, a.y - b.y), s: s};
      }
      var now = Date.now();
      if (ids.length === 1 && now - lastTap < 300) { s = s > 1 ? 1 : 3; clamp(); apply(); }
      lastTap = now;
    });
    box.addEventListener("pointermove", function (e) {
      var p = pts[e.pointerId]; if (!p) return;
      var ids = Object.keys(pts);
      if (ids.length === 2 && start) {
        p.x = e.clientX; p.y = e.clientY;
        var a = pts[ids[0]], b = pts[ids[1]];
        s = start.s * Math.hypot(a.x - b.x, a.y - b.y) / start.d; clamp(); apply();
      } else if (ids.length === 1 && s > 1) {
        x += e.clientX - p.x; y += e.clientY - p.y; p.x = e.clientX; p.y = e.clientY; apply();
      }
    });
    function up(e) { delete pts[e.pointerId]; if (Object.keys(pts).length < 2) start = null; }
    box.addEventListener("pointerup", up); box.addEventListener("pointercancel", up);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !box.hidden) close(); });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest(".zoomable"); if (!b || !b.dataset.zoom) return;
    if (!box) build();
    s = 1; x = 0; y = 0; apply();
    note.textContent = "Loading the full photo…";
    img.src = b.dataset.zoom; box.hidden = false; document.body.style.overflow = "hidden";
  });
})();
