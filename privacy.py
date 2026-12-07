"""Privacy and lockdown helpers for LawHa Collection Show. No API calls here.

- Photos: only real images (JPEG, PNG, WebP) under the size limit are accepted. Each one is
  re-drawn from its pixels, which drops GPS location, camera and date metadata. Photos keep
  their detail: up to 6000 px on the long side (about 27 megapixels), saved at near-lossless
  quality. iPhone HEIC photos are read directly when pillow-heif is installed.
"""
import base64
import binascii
import io

from PIL import Image, ImageOps, UnidentifiedImageError

try:                                   # iPhone photos (HEIC); optional so the checks run without it
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

MAX_IMAGE_BYTES = 30 * 1024 * 1024  # 30 MB per photo (new phones make big files)
MAX_SIDE = 6000                     # keeps brushstrokes and signatures; bigger would strain the server
JPEG_BEST = {"quality": 95, "subsampling": 0}   # near-lossless, full colour detail
ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "MPO": "image/jpeg",
                   "HEIF": "image/heic"}
Image.MAX_IMAGE_PIXELS = 60_000_000  # refuse absurdly large images ("decompression bombs")


class PhotoError(ValueError):
    """A photo we refuse. The message is safe to show the collector."""


def clean_photo(data_url: str) -> str:
    """Takes a data URL from the browser and returns a clean JPEG data URL with no metadata."""
    if not isinstance(data_url, str) or not data_url.startswith("data:image/") or ";base64," not in data_url:
        raise PhotoError("That file isn't a photo. Please use a JPEG, PNG or WebP image.")
    b64 = data_url.split(";base64,", 1)[1]
    if len(b64) * 3 // 4 > MAX_IMAGE_BYTES:
        raise PhotoError("That photo is larger than 30 MB. Please use a smaller one.")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise PhotoError("That photo couldn't be read. Please try it again.")
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ALLOWED_FORMATS:
            raise PhotoError("Please use a JPEG, PNG, WebP or iPhone (HEIC) photo.")
        img.load()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise PhotoError("That file isn't a photo we can read. Please use a JPEG, PNG or WebP image.")

    img = ImageOps.exif_transpose(img)  # keep it the right way up before the metadata goes
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    clean = Image.new("RGB", img.size)  # a fresh image: pixels only, no EXIF, GPS, XMP or ICC
    clean.paste(img)
    out = io.BytesIO()
    clean.save(out, format="JPEG", optimize=True, **JPEG_BEST)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def clean_show(show: dict) -> dict:
    """Cleans every photo in a show in place of the originals. Raises PhotoError with the work named."""
    for i, w in enumerate(show.get("works") or []):
        for key in ("photo", "paperwork"):
            if w.get(key):
                try:
                    w[key] = clean_photo(w[key])
                except PhotoError as e:
                    what = "paperwork photo" if key == "paperwork" else "photo"
                    raise PhotoError(f"Work {i + 1}, {what}: {e}")
    return show


def crop_photo(raw: bytes, box, pad: float = 0.02) -> bytes:
    """Crops a cleaned JPEG to box = [left, top, right, bottom] fractions, with a little margin."""
    img = Image.open(io.BytesIO(raw))
    w, h = img.size
    l, t, r, b = box
    area = (max(0, int((l - pad) * w)), max(0, int((t - pad) * h)),
            min(w, int((r + pad) * w)), min(h, int((b + pad) * h)))
    out = io.BytesIO()
    img.convert("RGB").crop(area).save(out, "JPEG", **JPEG_BEST)
    return out.getvalue()


def small_data_url(raw: bytes, side: int = 1024) -> str:
    """A smaller copy of a cleaned photo, for asking the AI (cheaper, and enough to read it)."""
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    img.thumbnail((side, side))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
