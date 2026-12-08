// One "Add photo" button: the phone itself offers the camera or the photo library.
// A small preview shows what will be saved.
// Without JavaScript the plain upload box still works (and phones offer the camera there too).
document.querySelectorAll("[data-photo]").forEach(function (wrap) {
  var input = wrap.querySelector("input[type=file]");
  var preview = wrap.querySelector(".photo-preview");
  wrap.querySelector(".photo-buttons").hidden = false;
  input.classList.add("visually-hidden");
  wrap.querySelectorAll("[data-pick]").forEach(function (btn) {
    btn.addEventListener("click", function () { input.click(); });
  });
  input.addEventListener("change", function () {
    var f = input.files && input.files[0];
    var name = wrap.querySelector(".photo-name");
    if (name) name.remove();
    if (!f) { preview.hidden = true; return; }
    if (!/^image\//.test(f.type)) {           // a PDF: just its name, no picture
      preview.hidden = true;
      name = document.createElement("p"); name.className = "photo-name small"; name.textContent = f.name;
      wrap.appendChild(name);
      return;
    }
    var r = new FileReader();
    r.onload = function () { preview.src = r.result; preview.hidden = false; };
    r.readAsDataURL(f);
  });
});
