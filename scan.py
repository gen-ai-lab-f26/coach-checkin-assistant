"""Turns a phone photo of an artwork into a clean "scan": finds the artwork's four corners,
straightens it, optionally trims the frame, and checks the photo's quality.
Runs on this server with OpenCV; nothing is sent anywhere."""
import cv2
import numpy as np

DETECT_SIDE = 1000
SMALL = 0.2        # a shape covering less of the photo than this needs the AI to agree it's the artwork


def _decode(raw: bytes):
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not an image")
    return img


def _encode(img) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
    return buf.tobytes()


def _order(pts):
    pts = np.array(pts, dtype="float32").reshape(4, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], dtype="float32")


def find_quad(img, hint=None, min_area=0.06, max_area=0.97):
    """The artwork's four corners (in img pixels), or None. hint = [l, t, r, b] fractions from the AI."""
    h, w = img.shape[:2]
    k = DETECT_SIDE / max(h, w)
    small = cv2.resize(img, (int(w * k), int(h * k))) if k < 1 else img.copy()
    k = min(k, 1.0)
    sh, sw = small.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    v = float(np.median(gray))
    best, best_score = None, 0.0
    for lo, hi in ((0.66 * v, 1.33 * v), (30, 120), (10, 60)):
        edges = cv2.dilate(cv2.Canny(gray, lo, hi), np.ones((3, 3), np.uint8), iterations=2)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            if not min_area * sw * sh <= area <= max_area * sw * sh:
                continue
            peri = cv2.arcLength(c, True)
            for eps in (0.02, 0.03, 0.05):
                approx = cv2.approxPolyDP(c, eps * peri, True)
                if len(approx) == 4 and cv2.isContourConvex(approx):
                    break
            else:
                continue
            quad = _order(approx)
            if cv2.contourArea(quad) < 0.9 * cv2.contourArea(approx):
                continue                       # corners fell on top of each other: it would come out as a black picture
            # rectangular-ish: opposite sides within 35% of each other
            a, b = np.linalg.norm(quad[0] - quad[1]), np.linalg.norm(quad[3] - quad[2])
            c1, d = np.linalg.norm(quad[0] - quad[3]), np.linalg.norm(quad[1] - quad[2])
            if min(a, b) / max(a, b) < 0.65 or min(c1, d) / max(c1, d) < 0.65:
                continue
            score, share = area, area / (sw * sh)
            if hint is None and share < SMALL:
                continue                       # probably a shape inside the picture, not the picture
            if hint:
                x0, y0, x1, y1 = quad[:, 0].min() / sw, quad[:, 1].min() / sh, quad[:, 0].max() / sw, quad[:, 1].max() / sh
                ix = max(0, min(x1, hint[2]) - max(x0, hint[0])) * max(0, min(y1, hint[3]) - max(y0, hint[1]))
                union = (x1 - x0) * (y1 - y0) + (hint[2] - hint[0]) * (hint[3] - hint[1]) - ix
                overlap = ix / union if union else 0
                if overlap < 0.4 and share < SMALL:
                    continue                   # small, and not where the AI sees the artwork
                score *= 0.3 + overlap
            if score > best_score:
                best, best_score = quad, score
    return None if best is None else best / k


def warp(img, quad):
    tl, tr, br, bl = quad
    width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
    height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(quad, dst), (width, height))


def _peel(img):
    """Cuts plain bands (a frame's colour) off each edge. Returns (image, how many px cut per side)."""
    h, w = img.shape[:2]
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype("float32")
    cuts = []
    for side in range(4):
        a = np.rot90(lab, side)                 # look at each edge in turn as the "top"
        n = a.shape[0]
        means, stds = a.mean(1), a.std(1).mean(1)
        k = 0
        for s0 in range(max(1, int(n * 0.03))):  # the frame may start after a sliver of wall
            if stds[s0] > 14:
                continue
            e = s0
            while e < int(n * 0.15) and stds[e] <= 14 and np.linalg.norm(means[e] - means[s0]) <= 22:
                e += 1
            if e - s0 >= max(2, n * 0.006):
                k = e
                break
        cuts.append(k)
    # rot90 turns counter-clockwise: side 1 puts the right edge on top, side 3 the left edge
    top, right, bottom, left = cuts[0], cuts[1], cuts[2], cuts[3]
    pad = lambda k, n: k + int(n * 0.004) if k else 0
    t, b, l, r = pad(top, h), pad(bottom, h), pad(left, w), pad(right, w)
    return img[t: h - b, l: w - r], (t, r, b, l)


def trim_frame(flat):
    """Inside a straightened, framed work, find the picture itself and cut the frame away."""
    h, w = flat.shape[:2]
    out = None
    inner = find_quad(flat, min_area=0.45, max_area=0.94)
    if inner is not None:
        x0, y0 = inner[:, 0].min(), inner[:, 1].min()
        x1, y1 = inner[:, 0].max(), inner[:, 1].max()
        margins = (x0 / w, y0 / h, 1 - x1 / w, 1 - y1 / h)
        if all(0.005 < m < 0.2 for m in margins):   # an even border all round looks like a frame
            out = warp(flat, inner)
    peeled, cuts = _peel(out if out is not None else flat)
    if out is None and sum(1 for c in cuts if c) < 3:   # no frame found on at least three sides
        return None
    return _shave(peeled)


def _shave(img):
    """Takes off any thin line of frame left on an edge: rows or columns at the edge that are much
    darker or lighter than the picture just inside them (up to 3% per side), plus a hair more."""
    lum = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype("float32")
    cuts = []
    for side in range(4):
        a = np.rot90(lum, side)
        n = a.shape[0]
        inside = np.median(a[int(n * 0.04): int(n * 0.08)].mean(1))
        k = 0
        while k < int(n * 0.03) and abs(a[k].mean() - inside) > 18:
            k += 1
        cuts.append(k + max(1, int(n * 0.004)))
    t, r, b, l = cuts
    h, w = img.shape[:2]
    return img[t: h - b, l: w - r]


def quality(img, quad=None) -> list:
    """Plain-language problems with the photo, empty if it's fine."""
    problems = []
    h, w = img.shape[:2]
    art = warp(img, quad) if quad is not None else img
    ah, aw = art.shape[:2]
    if min(ah, aw) < 700:
        problems.append("The artwork is small in the photo. Move closer so it fills most of the picture.")
    k = 1000 / max(ah, aw)
    g = cv2.cvtColor(cv2.resize(art, (int(aw * k), int(ah * k))) if k < 1 else art, cv2.COLOR_BGR2GRAY)
    if cv2.Laplacian(g, cv2.CV_64F).var() < 40:
        problems.append("The photo looks blurry. Hold the phone steady and tap the artwork to focus.")
    mean = float(g.mean())
    if mean < 55:
        problems.append("The photo is too dark. Turn on a light or move nearer a window.")
    elif mean > 230:
        problems.append("The photo is too bright. Step out of direct light.")
    hsv = cv2.cvtColor(art, cv2.COLOR_BGR2HSV)
    glare = float(((hsv[..., 2] > 248) & (hsv[..., 1] < 25)).mean())
    if glare > 0.03:
        problems.append("There's glare on the artwork. Move a little to the side so the light doesn't reflect.")
    if quad is None:
        problems.append("LawHa couldn't find the artwork's edges. Try a straight-on photo with all four corners in view.")
    else:
        tl, tr, br, bl = quad
        top, bottom = np.linalg.norm(tr - tl), np.linalg.norm(br - bl)
        left, right = np.linalg.norm(bl - tl), np.linalg.norm(br - tr)
        if min(top, bottom) / max(top, bottom) < 0.8 or min(left, right) / max(left, right) < 0.8:
            problems.append("The photo was taken at a strong angle. Stand straight in front of the artwork.")
    return problems


def make_scan(raw: bytes, hint=None, keep_frame=True) -> dict:
    """Returns {"scan": jpeg bytes or None, "found": bool, "framed": bool, "problems": [...]}."""
    img = _decode(raw)
    quad = find_quad(img, hint)
    problems = quality(img, quad)
    if quad is None:
        return {"scan": None, "found": False, "framed": False, "problems": problems}
    flat = warp(img, quad)
    inner = trim_frame(flat)
    out = flat if keep_frame or inner is None else inner
    return {"scan": _encode(out), "found": True, "framed": inner is not None, "problems": problems}
