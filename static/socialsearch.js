// Social search bar: as you type, people, artists, words and works pop up. Tap one to open it;
// press Enter to see everything that matches.
(function () {
  var form = document.querySelector(".sbar"); if (!form || form.dataset.ready) return; form.dataset.ready = "1";
  var input = form.querySelector(".sbar-input"), list = form.querySelector(".sbar-results"), timer = null, last = "";
  function show(items) {
    list.innerHTML = "";
    items.forEach(function (it, i) {
      var li = document.createElement("li"), a = document.createElement("a");
      a.href = it.url; a.setAttribute("role", "option"); a.className = "sbar-item" + (i === 0 ? " sbar-all" : "");
      var pic = document.createElement("span"); pic.className = it.img ? "sbar-thumb" : "avatar";
      if (it.img) { var im = document.createElement("img"); im.src = it.img; im.alt = ""; pic.appendChild(im); }
      else pic.textContent = it.kind === "Search" ? "⌕" : it.kind === "Word" ? "#" : (it.label || "?")[0];
      var txt = document.createElement("span"); txt.className = "sbar-text";
      var t = document.createElement("strong"); t.textContent = it.label; txt.appendChild(t);
      if (it.about) { var s = document.createElement("span"); s.className = "small muted"; s.textContent = it.about; txt.appendChild(s); }
      var k = document.createElement("span"); k.className = "badge"; k.textContent = it.kind === "Search" ? "" : it.kind;
      a.appendChild(pic); a.appendChild(txt); if (it.kind !== "Search") a.appendChild(k);
      li.appendChild(a); list.appendChild(li);
    });
    list.hidden = !items.length;
  }
  input.addEventListener("input", function () {
    var q = input.value.trim(); clearTimeout(timer);
    if (!q) { list.hidden = true; return; }
    timer = setTimeout(function () {
      last = q;
      fetch(form.dataset.suggest + "?q=" + encodeURIComponent(q), {credentials: "same-origin"})
        .then(function (r) { return r.ok ? r.json() : []; })
        .then(function (items) { if (q === last) show(items); }).catch(function () {});
    }, 150);
  });
  input.addEventListener("keydown", function (e) { if (e.key === "Escape") list.hidden = true; });
  document.addEventListener("click", function (e) { if (!form.contains(e.target)) list.hidden = true; });
})();
