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
// The photo box, like a phone's photo editor: pinch or scroll to zoom, drag to move. The box takes the
// artwork's shape from its size (or a shape from the small dropdown). The sums match app.view_box, so
// what you see here is what gets saved. Without JavaScript the photo is simply kept as it is.
(function () {
  var box = document.querySelector("[data-framer]");
  if (!box) return;
  var stage = box.querySelector(".framer-stage"), img = stage.querySelector("img");
  var shape = box.querySelector(".framer-shape"), sizeBox = document.querySelector('[name="size"]');
  var field = function (n) { return box.querySelector('[name="view_' + n + '"]'); };
  var v = { zoom: Number(field("zoom").value) || 1, x: Number(field("x").value || 0.5), y: Number(field("y").value || 0.5) };
  var FIXED = { square: 1, tall: 0.8, wide: 1.5 };
  function artAspect(photo) {
    var nums = ((sizeBox && sizeBox.value) || "").match(/\d+(?:[.,]\d+)?/g) || [];
    nums = nums.map(function (n) { return Number(n.replace(",", ".")); }).filter(function (n) { return n > 0; }).slice(0, 2);
    if (nums.length < 2) return photo;
    var a = nums[0] / nums[1], b = nums[1] / nums[0];
    return Math.abs(Math.log(a / photo)) <= Math.abs(Math.log(b / photo)) ? a : b;
  }
  function draw() {
    var W = img.naturalWidth, H = img.naturalHeight;
    if (!W || !H) return;
    var A = FIXED[shape.value] || artAspect(W / H);
    stage.style.aspectRatio = String(A);
    var vw = W / H > A ? W : H * A, vh = W / H > A ? W / A : H;
    vw /= v.zoom; vh /= v.zoom;
    var cx = vw >= W ? W / 2 : Math.min(Math.max(v.x * W, vw / 2), W - vw / 2);
    var cy = vh >= H ? H / 2 : Math.min(Math.max(v.y * H, vh / 2), H - vh / 2);
    v.x = cx / W; v.y = cy / H;                 // keep the clamped place, so a drag never gets stuck
    var k = stage.clientWidth / vw;
    img.style.width = W * k + "px"; img.style.height = H * k + "px";
    img.style.left = (vw / 2 - cx) * k + "px"; img.style.top = (vh / 2 - cy) * k + "px";
    box.k = k; box.W = W; box.H = H;
  }
  function save() {
    field("zoom").value = v.zoom.toFixed(3); field("x").value = v.x.toFixed(4); field("y").value = v.y.toFixed(4);
  }
  function zoomBy(f) { v.zoom = Math.min(5, Math.max(1, v.zoom * f)); draw(); save(); }
  var pts = {}, last = null;
  stage.addEventListener("pointerdown", function (e) { stage.setPointerCapture(e.pointerId); pts[e.pointerId] = [e.clientX, e.clientY]; last = null; });
  stage.addEventListener("pointermove", function (e) {
    if (!pts[e.pointerId]) return;
    var prev = pts[e.pointerId]; pts[e.pointerId] = [e.clientX, e.clientY];
    var ids = Object.keys(pts);
    if (ids.length >= 2) {                       // pinch
      var a = pts[ids[0]], b = pts[ids[1]], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (last) zoomBy(d / last);
      last = d;
      return;
    }
    v.x -= (e.clientX - prev[0]) / (box.k * box.W);
    v.y -= (e.clientY - prev[1]) / (box.k * box.H);
    draw(); save();
  });
  ["pointerup", "pointercancel"].forEach(function (t) { stage.addEventListener(t, function (e) { delete pts[e.pointerId]; last = null; }); });
  stage.addEventListener("wheel", function (e) { e.preventDefault(); zoomBy(Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
  shape.addEventListener("change", function () { draw(); save(); });
  if (sizeBox) sizeBox.addEventListener("input", draw);
  box.querySelectorAll('input[name="photo_style"]').forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) img.src = r.dataset.src; });
  });
  img.addEventListener("load", draw);
  window.addEventListener("resize", draw);
  if (img.complete) draw();
})();
// Typing a detail (or picking a medium) means you know it: the menu beside it moves to "I remember"
// by itself, unless you already said you have paperwork.
document.querySelectorAll(".fact").forEach(function (row) {
  var from = row.querySelector('select[name^="src_"]');
  if (!from) return;
  function known(e) {
    if (e.target !== from && e.target.value && (from.value === "unknown" || from.value === "estimate")) from.value = "memory";
  }
  row.addEventListener("input", known);
  row.addEventListener("change", known);
});
