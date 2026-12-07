// Name bar: type a name, pick a person from the matches (like other social apps).
// mode "message" opens a conversation; mode "pick" fills the hidden "to" box of its form.
(function () {
  document.querySelectorAll(".namebar:not([data-ready])").forEach(function (bar) {
    bar.dataset.ready = "1";
    var input = bar.querySelector(".namebar-input"), list = bar.querySelector(".namebar-results"),
        hidden = bar.querySelector('input[name="to"]'), timer = null, last = "";
    function choose(p) {
      if (bar.dataset.mode === "message") { location.href = bar.dataset.goto + p.id; return; }
      hidden.value = p.id; input.value = p.name; list.hidden = true;
    }
    function show(people, q) {
      list.innerHTML = "";
      if (!people.length) {
        var none = document.createElement("li"); none.className = "namebar-none";
        none.textContent = "No one called “" + q + "” yet."; list.appendChild(none);
      }
      people.forEach(function (p) {
        var li = document.createElement("li"), b = document.createElement("button");
        b.type = "button"; b.setAttribute("role", "option");
        var av = document.createElement("span"); av.className = "avatar"; av.textContent = (p.name || "?")[0];
        var who = document.createElement("span"); var n = document.createElement("strong"); n.textContent = p.name;
        who.appendChild(n);
        if (p.about) { var a = document.createElement("span"); a.className = "small muted"; a.textContent = " · " + p.about; who.appendChild(a); }
        b.appendChild(av); b.appendChild(who);
        b.addEventListener("click", function () { choose(p); });
        li.appendChild(b); list.appendChild(li);
      });
      list.hidden = false;
    }
    input.addEventListener("input", function () {
      if (hidden) hidden.value = "";
      var q = input.value.trim();
      clearTimeout(timer);
      if (!q) { list.hidden = true; return; }
      timer = setTimeout(function () {
        last = q;
        fetch(bar.dataset.search + "?q=" + encodeURIComponent(q), {credentials: "same-origin"})
          .then(function (r) { return r.ok ? r.json() : []; })
          .then(function (people) { if (q === last) show(people, q); })
          .catch(function () {});
      }, 150);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { var first = list.querySelector("button"); if (first && !list.hidden) { e.preventDefault(); first.click(); } }
      if (e.key === "Escape") list.hidden = true;
    });
    document.addEventListener("click", function (e) { if (!bar.contains(e.target)) list.hidden = true; });
  });
})();
