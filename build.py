#!/usr/bin/env python3
"""Build yonawatson.com from the files in content/.

    python3 build.py            build the site into this folder (what GitHub Pages serves)
    python3 build.py serve      build a preview, drafts included, into _preview/ and serve it
                                at http://localhost:8000, rebuilding whenever you save a file

Needs: pip3 install markdown pyyaml pillow
"""
import subprocess
import colorsys
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import markdown
import yaml
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
IMAGES = CONTENT / "images"
SRC = ROOT / "src"
PAGE_DIRS = ["about", "notes", "experience", "projects", "writing", "photography", "art", "practices"]  # regenerated on every build

esc = partial(html.escape, quote=True)


def md(text):
    return markdown.markdown(text.strip(), extensions=["smarty", "toc"])


IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".webp")


EXIF_KEEP = {0x0112}            # Orientation: the only tag the picture needs to show the right way up
EXIF_IFD_KEEP = {0xA001}       # ColorSpace


def _clean_exif(raw):
    """A fresh EXIF block holding only the allowlisted tags: no place, time, camera, serial or maker notes."""
    old = Image.Exif()
    old.load(raw)
    ex = Image.Exif()
    for tag in EXIF_KEEP & set(old):
        ex[tag] = old[tag]
    sub = {t: v for t, v in old.get_ifd(0x8769).items() if t in EXIF_IFD_KEEP}
    if sub:
        ex[0x8769] = sub
    out = ex.tobytes()
    return out if out.startswith(b"Exif") else b"Exif\0\0" + out


JPEG_DECODE = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,  # frame headers
               0xC4, 0xCC, 0xDB, 0xDD, 0xDC}                                                 # DHT DAC DQT DRI DNL
PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"pHYs"}
WEBP_KEEP = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}
SIGNATURES = (b"http://ns.adobe.com/xap/1.0/", b"<x:xmpmeta", b"Photoshop 3.0", b"GPSLatitude", b"GPSLongitude")


def _jpeg_parts(data):
    """Walk a JPEG from start to its first real end-of-image marker, yielding (marker, bytes) for every
    segment and ("scan", bytes) for each run of entropy-coded image data. Fill bytes are skipped; anything
    malformed raises ValueError. Shared by the cleaner and the checker so they can't disagree."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    i = 2
    while True:
        if i + 2 > len(data) or data[i] != 0xFF:
            raise ValueError("malformed JPEG")
        marker = data[i + 1]
        if marker == 0xFF:          # fill byte
            i += 1
            continue
        if marker == 0xD9:
            yield marker, data[i:i + 2], i + 2
            return
        n = int.from_bytes(data[i + 2:i + 4], "big")
        if n < 2 or i + 2 + n > len(data):
            raise ValueError("malformed JPEG segment")
        yield marker, data[i:i + 2 + n], None
        i += 2 + n
        if marker == 0xDA:          # entropy-coded data runs to the next real marker
            j = i
            while j + 1 < len(data) and not (data[j] == 0xFF and data[j + 1] not in (0x00, 0xFF)
                                             and not 0xD0 <= data[j + 1] <= 0xD7):
                j += 1
            yield "scan", data[i:j], None
            i = j


def _clean_jpeg(data):
    """Rebuild the JPEG from an allowlist, across the whole file: JFIF, allowlisted EXIF, ICC colour profile,
    Adobe colour info, the segments needed to decode, and the image data. Everything else (XMP, Photoshop/IPTC,
    comments, MPF, segments between progressive scans that aren't for decoding, anything after the end)
    is dropped."""
    out = bytearray(b"\xff\xd8")
    for marker, seg, _ in _jpeg_parts(data):
        body = seg[4:]
        if marker == "scan" or marker in JPEG_DECODE or marker in (0xDA, 0xD9):
            out += seg
        elif marker == 0xE1 and body.startswith(b"Exif\0\0"):
            payload = _clean_exif(body)
            out += b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        elif (marker == 0xE0 and body.startswith(b"JFIF")) or (marker == 0xE2 and body.startswith(b"ICC_PROFILE")) \
                or (marker == 0xEE and body.startswith(b"Adobe")):
            out += seg
    return bytes(out)


def _png_extra(data):
    """PNG chunks outside the allowlist, or bytes after IEND."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return ["not a PNG"]
    i, extra = 8, []
    while i + 8 <= len(data):
        n, kind = int.from_bytes(data[i:i + 4], "big"), data[i + 4:i + 8]
        if kind not in PNG_KEEP:
            extra.append(kind.decode("latin-1"))
        i += 12 + n
        if kind == b"IEND":
            break
    if i != len(data):
        extra.append("data after IEND")
    return extra


def _webp_extra(data):
    """WebP chunks outside the allowlist, or bytes outside the RIFF container."""
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return ["not a WebP"]
    end, i, extra = 8 + int.from_bytes(data[4:8], "little"), 12, []
    while i + 8 <= end:
        kind, n = data[i:i + 4], int.from_bytes(data[i + 4:i + 8], "little")
        if kind not in WEBP_KEEP:
            extra.append(kind.decode("latin-1").strip())
        i += 8 + n + (n & 1)
    if end != len(data):
        extra.append("data outside the container")
    return extra


def _identifying(path):
    """What, if anything, in this file goes beyond the picture itself. Three independent checks: the EXIF
    allowlist as Pillow reads it, the file's structure against the cleaner's allowlist, and a raw search for
    metadata signatures anywhere in the bytes."""
    data = path.read_bytes()
    found = [f"{sig.decode()} text" for sig in SIGNATURES if sig in data]
    with Image.open(path) as im:
        fmt = im.format
        for frame in range(getattr(im, "n_frames", 1)):
            im.seek(frame)
            ex = im.getexif()
            extra = (set(ex) - EXIF_KEEP - {0x8769}) | (set(ex.get_ifd(0x8769)) - EXIF_IFD_KEEP)
            if extra:
                found.append(f"EXIF tags {sorted(extra)[:6]} (frame {frame + 1})")
            if any(k in im.info for k in ("xmp", "XML:com.adobe.xmp", "comment")):
                found.append(f"XMP or comment (frame {frame + 1})")
    try:
        if fmt in ("JPEG", "MPO"):
            if _clean_jpeg(data) != data:
                found.append("JPEG segments or trailing data outside the allowlist")
        elif fmt == "PNG":
            found += [f"PNG {x}" for x in _png_extra(data)]
        elif fmt == "WEBP":
            found += [f"WebP {x}" for x in _webp_extra(data)]
        else:
            found.append(f"{fmt} is not a format the cleaner supports")
    except ValueError as e:
        found.append(str(e))
    return found


def strip_location(folder):
    """The repo is public and GitHub Pages serves content/ too, so source images must not say where they were
    taken. Cleans every image in place (JPEG pixels are never re-encoded) and stops the build if anything is
    left, or if there is a file it doesn't know how to clean."""
    for f in sorted(folder.rglob("*")):
        if f.is_dir() or "_heic-originals" in f.parts or f.name.startswith("."):
            continue
        if f.suffix.lower() not in IMAGE_TYPES:
            sys.exit(f"build stopped: {f.relative_to(CONTENT)} is not a JPEG, PNG or WebP, so its metadata can't be "
                     "checked. Convert it or move it out of content/images.")
        if not _identifying(f):
            continue
        with Image.open(f) as im:
            fmt = im.format
            if fmt not in ("JPEG", "MPO", "PNG", "WEBP"):
                sys.exit(f"build stopped: {f.relative_to(CONTENT)} is really a {fmt} file; save it as JPEG or PNG")
            if fmt in ("JPEG", "MPO"):  # MPO is the iPhone's multi-picture JPEG; only the main picture is kept
                try:
                    cleaned = _clean_jpeg(f.read_bytes())
                except ValueError as e:
                    sys.exit(f"build stopped: {f.relative_to(CONTENT)}: {e}")
            else:
                pixels = im.copy()
                keep = {"icc_profile": im.info["icc_profile"]} if im.info.get("icc_profile") else {}
        tmp = f.with_name(f.name + ".cleaning")
        if fmt in ("JPEG", "MPO"):
            tmp.write_bytes(cleaned)
        else:
            pixels.save(tmp, fmt, **keep, **({"lossless": True} if fmt == "WEBP" else {}))
        left = _identifying(tmp)
        if left:
            tmp.unlink()
            sys.exit(f"build stopped: couldn't clean {f.relative_to(CONTENT)} ({', '.join(left)})")
        tmp.replace(f)
        print(f"  removed location and camera data from {f.relative_to(CONTENT)}")


def convert_heic(folder):
    """iPhone HEIC photos anywhere under content/images become JPEGs; the originals move out of the way."""
    keep = folder / "_heic-originals"
    for heic in [f for f in folder.rglob("*") if f.suffix.lower() in (".heic", ".heif") and keep not in f.parents]:
        jpg = heic.with_suffix(".jpg")
        if not jpg.exists():
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "90", str(heic), "--out", str(jpg)],
                           check=True, capture_output=True)
        keep.mkdir(exist_ok=True)
        heic.rename(keep / heic.name)


def load_photos():
    """The photography folder decides what shows: every image in content/images/photography/ is on the page.
    photography.yml only adds order and captions. Photos it doesn't mention go at the end, by file name."""
    folder = CONTENT / "images" / "photography"
    files = sorted(f.name for f in folder.iterdir() if f.suffix.lower() in IMAGE_TYPES)
    listed = yaml.safe_load((CONTENT / "photography.yml").read_text(encoding="utf-8")) or []
    photos, seen = [], set()
    for ph in listed:
        name = ph["image"].split("/")[-1]
        if name in files and name not in seen:
            photos.append({**ph, "image": "photography/" + name}); seen.add(name)
    photos += [{"image": "photography/" + f} for f in files if f not in seen]
    return photos


def read_md(path):
    """Read a markdown file with optional YAML front matter."""
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        _, fm, body = text.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    meta["body"] = body
    meta["slug"] = path.stem
    return meta


def read_dir(folder, drafts):
    items = [read_md(p) for p in sorted(folder.glob("*.md")) if not p.name.startswith("_")]
    items = [i for i in items if drafts or not i.get("draft")]
    return sorted(items, key=lambda i: (i.get("order", 999), i["slug"]))


def plain(text, limit=160):
    """Markdown -> one line of plain text, for meta descriptions."""
    t = re.sub(r"<[^>]+>", "", md(text))
    t = html.unescape(" ".join(t.split()))
    return t if len(t) <= limit else t[: limit - 1].rsplit(" ", 1)[0] + "…"


def ld_script(data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


# ---------------------------------------------------------------- images

class Images:
    """Resizes images from content/images into <out>/img as WebP + JPEG, once."""

    def __init__(self, out):
        self.dir = out / "img"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.used = {"sources.json"}
        self.tints = {}
        # which source (by content hash) and settings made each output, so a changed photo or crop always
        # regenerates, whatever the file times say (a fresh GitHub checkout has no useful ones)
        mf = self.dir / "sources.json"
        self.made = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else {}
        self.hashes = {}

    def _open(self, name):
        src = IMAGES / name
        if not src.exists():
            sys.exit(f"Image not found: content/images/{name}")
        return src, ImageOps.exif_transpose(Image.open(src)).convert("RGB")

    def _fresh(self, path, src, settings):
        """True if path was made from exactly this source file with these settings. Otherwise it is
        recorded as about to be made, and the caller writes it."""
        self.used.add(path.name)
        if src not in self.hashes:
            self.hashes[src] = hashlib.sha256(src.read_bytes()).hexdigest()
        key = f"{self.hashes[src]} {settings}"
        if path.exists() and self.made.get(path.name) == key:
            return True
        self.made[path.name] = key
        return False

    def _save(self, im, stem, w, fmt, src):
        path = self.dir / f"{stem}-{w}.{fmt}"
        if not self._fresh(path, src, f"{w} {fmt} v1"):
            r = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS) if im.width > w else im
            if fmt == "webp":
                r.save(path, "WEBP", quality=78, method=6)
            else:
                r.save(path, "JPEG", quality=80, optimize=True, progressive=True)
        return path.name

    def variants(self, name, widths):
        src, im = self._open(name)
        stem = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")
        widths = sorted({min(w, im.width) for w in widths})
        webp = [(self._save(im, stem, w, "webp", src), w) for w in widths]
        jpg = [(self._save(im, stem, w, "jpg", src), w) for w in widths]
        if name not in self.tints:  # average colour, shown while the photo loads
            r, g, b = im.resize((1, 1), Image.BOX).getpixel((0, 0))
            self.tints[name] = f"#{r:02x}{g:02x}{b:02x}"
        return webp, jpg, widths[-1], round(im.height * widths[-1] / im.width)

    def picture(self, name, widths, sizes, alt, eager=False):
        webp, jpg, w, h = self.variants(name, widths)
        srcset = lambda vs: ", ".join(f"/img/{f} {w}w" for f, w in vs)
        load = 'fetchpriority="high" decoding="async"' if eager else 'loading="lazy" decoding="async"'
        return (f'<picture><source type="image/webp" srcset="{srcset(webp)}" sizes="{sizes}">'
                f'<img src="/img/{jpg[-1][0]}" srcset="{srcset(jpg)}" sizes="{sizes}" '
                f'width="{w}" height="{h}" alt="{esc(alt)}" style="background:{self.tints[name]}" {load}></picture>')

    def crop(self, name, out_name, size, center=(0.5, 0.5), fmt="JPEG", zoom=1.0):
        """A fixed-size crop: the round portrait, social preview images, the touch icon."""
        src, im = self._open(name)
        path = self.dir / out_name
        if self._fresh(path, src, f"{size} {center} {fmt} {zoom} v1"):
            return "/img/" + out_name
        if zoom > 1:
            w, h = im.width / zoom, im.height / zoom
            x = min(max(center[0] * im.width - w / 2, 0), im.width - w)
            y = min(max(center[1] * im.height - h / 2, 0), im.height - h)
            im, center = im.crop((round(x), round(y), round(x + w), round(y + h))), (0.5, 0.5)
        out = ImageOps.fit(im, size, Image.LANCZOS, centering=center)
        if fmt == "JPEG":
            out.save(path, "JPEG", quality=82, optimize=True, progressive=True)
        elif fmt == "WEBP":
            out.save(path, "WEBP", quality=80, method=6)
        else:
            out.save(path, fmt, optimize=True)
        return "/img/" + out_name

    def prune(self):
        for p in self.dir.iterdir():
            if p.name not in self.used:
                p.unlink()
        made = {k: v for k, v in sorted(self.made.items()) if k in self.used}
        (self.dir / "sources.json").write_text(json.dumps(made, indent=0) + "\n", encoding="utf-8")


def art_palette(names, n=5):
    """A few colours taken from the paintings, for link and accent colours."""
    found = []
    for name in names:
        im = ImageOps.exif_transpose(Image.open(IMAGES / name)).convert("RGB")
        im.thumbnail((300, 300))
        q = im.quantize(16, method=Image.Quantize.MEDIANCUT)
        pal = q.getpalette()
        for count, i in sorted(q.getcolors(), reverse=True):
            r, g, b = pal[i * 3:i * 3 + 3]
            h, sat, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            if sat >= 0.3 and 0.35 <= v <= 0.9:
                found.append((h, (r, g, b)))
    chosen = []
    for h, rgb in found:  # most common first, skipping hues already taken
        if all(min(abs(h - c), 1 - abs(h - c)) > 0.025 for c, _ in chosen):
            chosen.append((h, rgb))
    return ["#%02x%02x%02x" % rgb for _, rgb in chosen[:n]] or ["#4e7279", "#cb8f6e", "#851411"]


def busiest_spot(path):
    """Where in a picture the kaleidoscope should cut its pieces from: the most detailed patch, away from
    the edges. Returned in the shader's coordinates (x and y from -1 to 1, y pointing up)."""
    from PIL import ImageFilter
    im = Image.open(path).convert("L").resize((64, 64))
    edges = im.filter(ImageFilter.FIND_EDGES).filter(ImageFilter.BoxBlur(6))
    px = edges.load()
    best = max(((px[x, y], x, y) for x in range(14, 50) for y in range(14, 50)))
    return [round(best[1] / 32 - 1, 2), round(1 - best[2] / 32, 2)]


# Decides, before the first paint, whether the portrait opens as a kaleidoscope: not for reduced motion,
# and not when you've just come from another page of the site (a reload plays it again).
# the portrait's kaleidoscope opening plays on every visit to the home page (not with reduced motion)
KALEIDO_HEAD = ("<script>if(!matchMedia('(prefers-reduced-motion: reduce)').matches)"
                "document.documentElement.classList.add('kal')</script>")


# ---------------------------------------------------------------- pages

class Site:
    def __init__(self, out, drafts):
        self.out, self.drafts = out, drafts
        self.cfg = yaml.safe_load((CONTENT / "site.yml").read_text(encoding="utf-8"))
        self.url = self.cfg["url"].rstrip("/")
        self.imgs = Images(out)
        self.template = (SRC / "template.html").read_text(encoding="utf-8")
        self.pages = []  # paths for the sitemap
        # the stylesheet is linked as /style.css?v=<this>, so a changed stylesheet is fetched at once
        # instead of browsers keeping an old copy for a while (GitHub Pages lets them cache it 10 minutes)
        self.css_version = hashlib.sha256((SRC / "style.css").read_bytes()).hexdigest()[:10]

    def nav(self, active):
        items = [("/", self.cfg["name"], "home"), ("/#projects", "Projects", "projects"),
                 ("/writing/", "Writing", "writing"), ("/notes/", "Notes", "notes"),
                 ("/photography/", "Photography", "photography"), ("/art/", "Art", "art")]
        return "".join(f'<a href="{h}"' + (' aria-current="page"' if k == active else "") + f">{esc(t)}</a>"
                       for h, t, k in items)

    def footer(self, active=""):
        """Quieter pages live down here: experience, then elsewhere online."""
        inner = [("/experience/", "Experience", "experience")]
        links = [f'<a href="{h}"' + (' aria-current="page"' if k == active else "") + f">{t}</a>" for h, t, k in inner]
        links += [f'<a href="{esc(l["url"])}" rel="me">{esc(l["label"])}</a>' for l in self.cfg.get("links", [])]
        return " · ".join(links)

    def write(self, path, *, title, description, body, active, image=None, image_alt="", jsonld=None,
              og_type="website", extra_head="", listed=True):
        values = {
            "title": esc(title),
            "description": esc(description),
            "url": self.url + path,
            "site_name": esc(self.cfg["name"]),
            "og_type": og_type,
            "image": self.url + (image or self.og_image),
            "image_alt": esc(image_alt or self.cfg["photo_alt"]),
            "nav": self.nav(active),
            "body": body,
            "footer_links": self.footer(active),
            "name": esc(self.cfg["name"]),
            "year": str(datetime.datetime.now(datetime.timezone.utc).date().year),
            "jsonld": ld_script(jsonld) if jsonld else "",
            "extra_head": extra_head,
            "css_version": self.css_version,
            "analytics": self.analytics() if listed else "",
        }
        page = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], self.template)
        dest = self.out / path.lstrip("/") / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(page, encoding="utf-8")
        if listed:
            self.pages.append(path)

    def analytics(self):
        """GoatCounter visitor counting (site.yml: goatcounter). Cookie-free, so no consent banner.
        Only on the live build: the local preview never counts, and neither does the private composer page."""
        code = self.cfg.get("goatcounter")
        if self.drafts or not code:
            return ""
        return (f'<script data-goatcounter="https://{esc(str(code))}.goatcounter.com/count" '
                'async src="//gc.zgo.at/count.js"></script>\n')

    def person(self):
        c = self.cfg
        school = {"@type": "CollegeOrUniversity", "name": c["school"], "url": c.get("school_url")}
        return {
            "@type": "Person", "@id": self.url + "/#person", "name": c["name"],
            "givenName": c.get("first_name"), "familyName": c.get("last_name"),
            "url": self.url + "/", "image": self.url + self.square_image,
            "jobTitle": c.get("job_title"), "description": " ".join(c["description"].split()),
            "affiliation": school, "alumniOf": school,
            "knowsAbout": c.get("knows_about", []),
            "sameAs": [l["url"] for l in c.get("links", []) if l["url"].startswith("http")],
        }

    def meta_line(self, p):
        when, role = str(p.get("when", "")), p.get("role", "")
        return esc(when) + (" · " if when and role else "") + esc(role)

    # ------------------------------------------------------------ build

    def build(self):
        c, imgs = self.cfg, self.imgs
        convert_heic(CONTENT / "images")
        strip_location(CONTENT / "images")
        photos = load_photos()
        self.og_image = imgs.crop(c["photo"], "og.jpg", (1200, 630), center=(0.5, 0.22))
        self.square_image = imgs.crop(c["photo"], "profile-square.jpg", (600, 600), center=(0.6, 0.3), zoom=1.6)
        imgs.crop(c["photo"], "apple-touch-icon.png", (180, 180), center=(0.59, 0.28), fmt="PNG", zoom=4)
        center = tuple(c.get("photo_center", [0.55, 0.42]))
        p_webp = [imgs.crop(c["photo"], f"portrait-{s}.webp", (s, s), center, "WEBP") for s in (320, 640)]
        p_jpg = [imgs.crop(c["photo"], f"portrait-{s}.jpg", (s, s), center) for s in (320, 640)]

        projects = read_dir(CONTENT / "projects", self.drafts)
        practices = read_dir(CONTENT / "practices", self.drafts)
        art = yaml.safe_load((CONTENT / "art.yml").read_text(encoding="utf-8")) or []
        notes = sorted(read_dir(CONTENT / "notes", self.drafts), key=lambda w: str(w.get("date", "")), reverse=True)
        home = read_md(CONTENT / "home.md")
        writing = read_dir(CONTENT / "writing", self.drafts)
        palette = c.get("ring_colors") or art_palette([a["image"] for a in art[:2]])

        # ---- Home
        sizes = "(max-width: 700px) 240px, 340px"
        body = (
            '<main class="home"><section class="first-screen">'
            f'<h1>{esc(c["name"])}</h1>'
            '<div class="portrait-wrap"><picture class="portrait">'
            f'<source type="image/webp" srcset="{p_webp[0]} 320w, {p_webp[1]} 640w" sizes="{sizes}">'
            f'<img src="{p_jpg[1]}" srcset="{p_jpg[0]} 320w, {p_jpg[1]} 640w" sizes="{sizes}" '
            f'width="640" height="640" alt="{esc(c["photo_alt"])}" fetchpriority="high"></picture>'
            '</div>'
            f'<div class="bio">{md(home["body"])}</div>'
        )
        # The rest of the home page is the whole site in the order of the top bar: each section is a preview
        # with a link to its full page.
        sections = []
        if projects:  # every project as an overview; Read more opens it in place
            sections.append(("projects", "Projects", "/#projects",
                             "".join(self.project_article(p, on_home=True) for p in projects)
                             # the "Show less" at the bottom of a write-up folds it and brings the project back into view
                             + "<script>document.addEventListener('click',e=>{const b=e.target.closest('.collapse');if(!b)return;"
                               "const d=b.closest('details');d.open=false;d.closest('article').scrollIntoView({block:'start'})})</script>",
                             ""))
        if writing:
            sections.append(("writing", "Writing", "/writing/", self.writing_list(writing, "writing"),
                             '<a href="/writing/">All writing</a>'))
        if notes:
            sections.append(("notes", "Notes", "/notes/", self.writing_list(notes[:3], "notes"),
                             '<a href="/notes/">All notes</a>'))
        if photos:
            grid = "".join(f"<figure>{imgs.picture(ph['image'], [600, 1000, 1400], '(max-width: 700px) 46vw, 250px', ph.get('alt') or '')}</figure>"
                           for ph in photos[:6])
            sections.append(("photography", "Photography", "/photography/", f'<div class="home-photos">{grid}</div>',
                             f'<a href="/photography/">All {len(photos)} photographs</a>'))
        if art:
            pieces = ""
            for a in art:
                pic = imgs.picture(a["image"], [480, 900, 1400], "(max-width: 700px) 92vw, 370px", a.get("alt", a["title"]))
                cap = esc(a["title"]) + (f', {esc(str(a["year"]))}' if a.get("year") else "")
                pieces += f"<figure>{pic}<figcaption>{cap}</figcaption></figure>"
            sections.append(("art", "Art", "/art/", f'<div class="gallery art-grid">{pieces}</div>',
                             '<a href="/art/">Art, with notes</a>'))
        body += "</section>"
        for key, label, href, inner, all_link in sections:
            body += (f'<section class="home-sec home-{key}" id="{key}"><h2><a href="{href}">{label}</a></h2>{inner}'
                     + (f'<p class="all">{all_link}</p>' if all_link else "") + "</section>")
        body += ("</main>" + '<script type="application/json" id="portraits">'
                 + json.dumps(self.portraits(p_webp, p_jpg)).replace("</", "<\\/") + "</script>"
                 + "<script>" + (SRC / "kaleido.js").read_text(encoding="utf-8") + "</script>"
                 + self.squiggle())
        self.palette = palette
        self.write("/", title=c["title"], description=" ".join(c["description"].split()), body=body,
                   active="home", og_type="profile",
                   extra_head=(KALEIDO_HEAD + f'<link rel="preload" as="image" type="image/webp" imagesrcset="{p_webp[0]} 320w, '
                               f'{p_webp[1]} 640w" imagesizes="{sizes}">'
                               f'<meta property="profile:first_name" content="{esc(c.get("first_name", ""))}">'
                               f'<meta property="profile:last_name" content="{esc(c.get("last_name", ""))}">'),
                   jsonld={"@context": "https://schema.org", "@graph": [
                       {"@type": "ProfilePage", "@id": self.url + "/#page", "url": self.url + "/", "name": c["title"],
                        "dateModified": datetime.datetime.now(datetime.timezone.utc).date().isoformat(), "mainEntity": {"@id": self.url + "/#person"}},
                       self.person()]})

        # ---- About and Writing: each is a list of pieces, and each piece gets its own page
        self.pieces("writing", "Writing", writing, c.get("writing_intro"), f"Personal essays by {c['name']}.")
        self.pieces("notes", "Notes", notes, c.get("notes_intro"), f"Creative writing by {c['name']}.",
                    after='<p class="add-note"><a href="/notes/new/">Add a note</a></p>')
        self.composer(writing, notes)

        # ---- Photography
        intro = f'<p class="intro">{esc(c["photography_intro"])}</p>' if c.get("photography_intro") else ""
        body = '<main class="page wide"><h2>Photography</h2>' + intro + '<div class="photos">'
        for ph in photos:
            pic = imgs.picture(ph["image"], [600, 1000, 1400], "(max-width: 700px) 92vw, 440px",
                               ph.get("alt") or ph.get("caption") or ph.get("place", ""))
            bits = [esc(str(x)) for x in (ph.get("caption"), ph.get("place"), ph.get("when")) if x]
            body += f'<figure>{pic}' + (f'<figcaption>{" · ".join(bits)}</figcaption>' if bits else "") + "</figure>"
        body += "</div></main>"
        og_ph = imgs.crop(photos[0]["image"], "og-photography.jpg", (1200, 630)) if photos else None
        self.write("/photography/", title=f"Photography | {c['name']}", active="photography", body=body,
                   description=f"Photographs by {c['name']}: places and things worth stopping for.",
                   image=og_ph, image_alt=photos[0].get("caption", "") if photos else "")

        # ---- Experience
        jobs = yaml.safe_load((CONTENT / "experience.yml").read_text(encoding="utf-8")) or []
        body = '<main class="page narrow"><h2>Experience</h2>'
        for j in jobs:
            where = " · ".join(esc(str(x)) for x in (j.get("when"), j.get("place")) if x)
            points = "".join(f"<li>{esc(x)}</li>" for x in j.get("points", []))
            more = f'<p class="read"><a href="{esc(j["link"])}">Read more</a></p>' if j.get("link") else ""
            org = f', <span class="org">{esc(j["org"])}</span>' if j.get("org") else ""
            body += (f'<section class="job"><h3>{esc(j["role"])}{org}</h3>'
                     + (f'<p class="meta">{where}</p>' if where else "")
                     + (f"<ul>{points}</ul>" if points else "") + more + "</section>")
        body += "</main>"
        self.write("/experience/", title=f"Experience | {c['name']}", active="experience", body=body,
                   description=f"Work experience of {c['name']}: " + ", ".join(j["org"] for j in jobs if j.get("org")) + ".")

        # ---- Projects: all of them are on the home page; each also has its own page to link to
        (self.out / "projects").mkdir(exist_ok=True)
        (self.out / "projects" / "index.html").write_text(self.redirect("/#projects"), encoding="utf-8")
        for i, p in enumerate(projects):
            self.project_page(p, projects[(i + 1) % len(projects)] if len(projects) > 1 else None)

        # ---- Art
        body = '<main class="page wide"><h2>Art</h2><div class="gallery">'
        for a in art:
            pic = imgs.picture(a["image"], [480, 900, 1400], "(max-width: 700px) 92vw, 420px", a.get("alt", a["title"]))
            cap = esc(a["title"]) + (f', {esc(str(a["year"]))}' if a.get("year") else "")
            note = f'<span class="note">{esc(a["note"])}</span>' if a.get("note") else ""
            body += f"<figure>{pic}<figcaption>{cap}{note}</figcaption></figure>"
        body += "</div></main>"
        og_art = imgs.crop(art[0]["image"], "og-art.jpg", (1200, 630)) if art else None
        self.write("/art/", title=f"Art | {c['name']}", description=f"Drawings and paintings by {c['name']}.",
                   body=body, active="art", image=og_art, image_alt=art[0]["title"] if art else "")

        # ---- Practices
        intro = f'<p class="intro">{esc(c["practices_intro"])}</p>' if c.get("practices_intro") else ""
        body = '<main class="page narrow"><h2>Practices</h2>' + intro
        for p in practices:
            since = f'<p class="meta">since {esc(str(p["since"]))}</p>' if p.get("since") else ""
            draft = '<p class="draft">Draft: only visible in the local preview.</p>' if p.get("draft") else ""
            body += f'<section class="practice"><h3>{esc(p["title"])}</h3>{since}{draft}{md(p["body"])}</section>'
        body += "</main>"
        self.write("/practices/", title=f"Practices | {c['name']}", active="practices", body=body,
                   description=f"The crafts and hobbies {c['name']} keeps coming back to.")

        self.extras()
        imgs.prune()
        print(f"Built {'_preview' if self.drafts else '.'}: {len(projects)} projects, {len(writing)} writing, "
              f"{len(photos)} photos, {len(art)} art pieces, {len(practices)} practices"
              f"{' (drafts shown)' if self.drafts else ''}.", flush=True)

    @staticmethod
    def long_date(d):
        if isinstance(d, datetime.date):
            return f"{d:%B} {d.day}, {d.year}"
        return esc(str(d)) if d else ""

    def pieces(self, key, label, items, intro, description, after=""):
        c = self.cfg
        intro = f'<p class="intro">{esc(intro)}</p>' if intro else ""
        self.write(f"/{key}/", title=f"{label} | {c['name']}", active=key, description=description,
                   body=f'<main class="page narrow"><h2>{label}</h2>' + intro + self.writing_list(items, key) + after + "</main>")
        for w in items:
            path = f"/{key}/{w['slug']}/"
            draft = '<p class="draft">Draft: only visible in the local preview.</p>' if w.get("draft") else ""
            date = self.long_date(w.get("date"))
            self.write(path, title=f"{w['title']} | {c['name']}", active=key, og_type="article",
                       description=w.get("summary") or plain(w["body"]),
                       body=(f'<main class="page narrow essay"><p class="crumb"><a href="/{key}/">{label}</a></p>'
                             f'<h2>{esc(w["title"])}</h2>' + (f'<p class="meta">{date}</p>' if date else "") + draft
                             + f'<div class="prose">{self.body_with_photos(w["body"])}</div></main>'),
                       jsonld={"@context": "https://schema.org", "@type": "Article", "headline": w["title"],
                               "url": self.url + path,
                               **({"datePublished": str(w["date"])} if w.get("date") else {}),
                               "author": {"@type": "Person", "name": c["name"], "url": self.url + "/"}})

    def squiggle(self):
        """The hand-drawn squiggle (src/squiggle.svg, made by tools/trace_squiggle.py) and the script
        that draws it as the page scrolls. Nothing if the file isn't there."""
        f = SRC / "squiggle.svg"
        if not f.exists():
            return ""
        svg = f.read_text(encoding="utf-8").strip()
        w, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
        svg = svg.replace("<svg ", '<svg class="squiggle" aria-hidden="true" focusable="false" ', 1)
        return f"<style>:root{{--sq-ratio:{w / h:.4f}}}</style>" + svg + "<script>" + (SRC / "squiggle.js").read_text(encoding="utf-8") + "</script>"

    def composer(self, writing, notes):
        """/notes/new/: write a piece in the browser, then commit it to GitHub (see src/compose.js).
        Not linked anywhere and kept out of search; only someone signed in to GitHub with access can commit."""
        c = self.cfg
        existing = [{"section": k, "title": w["title"], "path": f"content/{k}/{w['slug']}.md"}
                    for k, items in (("writing", writing), ("notes", notes)) for w in items]
        cfg = {"repo": c.get("repo", ""), "branch": c.get("branch", "main"), "existing": existing}
        self.write("/notes/new/", title=f"New piece | {c['name']}", description="Write a new piece.",
                   active="notes", listed=False, extra_head='<meta name="robots" content="noindex">',
                   body=((SRC / "compose.html").read_text(encoding="utf-8")
                         + '<script type="application/json" id="compose-cfg">'
                         + json.dumps(cfg).replace("</", "<\\/") + "</script>"
                         + "<script>" + (SRC / "compose.js").read_text(encoding="utf-8") + "</script>"))

    def writing_list(self, items, key="writing"):
        rows = ""
        for w in items:
            href = f"/{key}/{w['slug']}/"
            draft = '<span class="draft">draft</span> ' if w.get("draft") else ""
            date = self.long_date(w.get("date"))
            rows += (f'<li><a class="title" href="{href}">{esc(w["title"])}</a>'
                     + (f'<span class="meta">{draft}{date}</span>' if date or draft else "")
                     + (f'<p>{esc(w["summary"])}</p>' if w.get("summary") else "") + "</li>")
        return f'<ul class="writing-list">{rows}</ul>' if rows else '<p class="intro">Nothing here yet.</p>'

    def redirect(self, new):
        c = self.cfg
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(c["name"])}</title>'
                f'<link rel="canonical" href="{self.url}{new}"><meta http-equiv="refresh" content="0; url={new}"></head>'
                f'<body><a href="{new}">Continue</a></body></html>\n')

    def portraits(self, p_webp, p_jpg):
        """The home portrait plus the easter-egg photos (site.yml, portrait_more), each with the spot
        its kaleidoscope is cut from."""
        imgs, c = self.imgs, self.cfg
        out = [{"webp": p_webp, "jpg": p_jpg, "alt": c["photo_alt"], "spot": busiest_spot(imgs.dir / p_jpg[1][5:])}]
        for e in c.get("portrait_more") or []:
            if not (IMAGES / e["image"]).exists():
                print(f"  portrait_more: {e['image']} is missing, skipped", flush=True)
                continue
            center, zoom = tuple(e.get("center", [0.5, 0.5])), float(e.get("zoom", 1))
            key = hashlib.md5(f"{e['image']}{center}{zoom}".encode()).hexdigest()[:8]  # new crop when these change
            webp = [imgs.crop(e["image"], f"portrait-{key}-{s}.webp", (s, s), center, "WEBP", zoom=zoom) for s in (320, 640)]
            jpg = [imgs.crop(e["image"], f"portrait-{key}-{s}.jpg", (s, s), center, zoom=zoom) for s in (320, 640)]
            out.append({"webp": webp, "jpg": jpg, "alt": e.get("alt", c["photo_alt"]),
                        "spot": busiest_spot(imgs.dir / jpg[1][5:])})
        return out

    def body_with_photos(self, text):
        """Markdown, plus photo lines inside a write-up:
            [[photo: File.jpg | caption]]
            [[pair: First.jpg | caption || Second.jpg | caption]]
        """
        def figure(spec, sizes):
            name, _, caption = (x.strip() for x in spec.partition("|"))
            pic = self.imgs.picture(name, [600, 1000, 1400], sizes, caption or name)
            return f"<figure>{pic}" + (f"<figcaption>{esc(caption)}</figcaption>" if caption else "") + "</figure>"

        def replace(m):
            kind, spec = m.group(1), m.group(2)
            if kind == "pair":
                figs = "".join(figure(x, "(max-width: 700px) 92vw, 370px") for x in spec.split("||"))
                return f'\n<div class="gallery two">{figs}</div>\n'
            return f'\n<div class="inline-photo">{figure(spec, "(max-width: 820px) 92vw, 760px")}</div>\n'

        return md(re.sub(r"^\[\[(photo|pair):(.+?)\]\]\s*$", replace, text, flags=re.M))

    def project_article(self, p, on_home=False):
        """One project in full: title, summary, main photo, write-up, gallery. Used on the home page (where
        everything shifts down a heading level) and on the project's own page."""
        imgs, slug = self.imgs, p["slug"]
        hero = imgs.picture(p["image"], [800, 1400], "(max-width: 820px) 92vw, 760px",
                            p.get("image_alt", p["title"]), eager=not on_home)
        cap = f'<figcaption>{esc(p["image_caption"])}</figcaption>' if p.get("image_caption") else ""
        gallery = ""
        for g in p.get("gallery", []):
            gpic = imgs.picture(g["image"], [600, 1000], "(max-width: 820px) 92vw, 370px",
                                g.get("alt", g.get("caption", "")))
            gcap = f'<figcaption>{esc(g["caption"])}</figcaption>' if g.get("caption") else ""
            gallery += f"<figure>{gpic}{gcap}</figure>"
        links = "".join(f'<a href="{esc(l["url"])}">{esc(l["label"])}</a>' for l in p.get("links", []))
        draft = '<p class="draft">Draft: only visible in the local preview.</p>' if p.get("draft") else ""
        prose = self.body_with_photos(p["body"])
        # several write-ups share one page, so their heading anchors get the project's name in front
        prose = re.sub(r' id="([^"]+)"', rf' id="{slug}-\1"', prose)
        prose = re.sub(r'href="#([^"]+)"', rf'href="#{slug}-\1"', prose)
        h = "h3" if on_home else "h2"
        if on_home:
            prose = re.sub(r"<(/?)h3", r"<\1h4", prose)
        rest = (f'<div class="prose">{prose}</div>'
                + (f'<div class="gallery two">{gallery}</div>' if gallery else "")
                + (f'<p class="links">{links}</p>' if links else ""))
        if on_home:  # an overview; "Read more" opens the full write-up right there on the page
            return (
                f'<article class="project overview" id="{slug}">'
                f'<figure class="hero">{hero}</figure>'
                f'<{h} class="project-title">{esc(p["title"])}</{h}><p class="meta">{self.meta_line(p)}</p>{draft}'
                f'<p class="summary">{esc(p.get("summary", ""))}</p>'
                f'<details class="full"><summary><span class="open-label">Read more</span>'
                f'<span class="close-label">Show less</span></summary>'
                + (f'<p class="hero-caption">{esc(p["image_caption"])}</p>' if p.get("image_caption") else "")
                + rest + '<button type="button" class="collapse">Show less \u2191</button></details></article>')
        return (
            f'<article class="project" id="{slug}">'
            f'<{h} class="project-title">{esc(p["title"])}</{h}><p class="meta">{self.meta_line(p)}</p>{draft}'
            f'<p class="summary">{esc(p.get("summary", ""))}</p>'
            f'<figure class="hero">{hero}{cap}</figure>'
            + rest + "</article>")

    def project_page(self, p, nxt):
        imgs, c = self.imgs, self.cfg
        body = (
            '<main class="page project">'
            '<p class="crumb"><a href="/#projects">Projects</a></p>'
            + self.project_article(p)
            + '<nav class="pager" aria-label="More projects"><a href="/#projects">All projects</a>'
            + (f'<a href="/projects/{nxt["slug"]}/">Next: {esc(nxt["title"])}</a>' if nxt else "")
            + "</nav></main>")
        og = imgs.crop(p["image"], f"og-{p['slug']}.jpg", (1200, 630), center=tuple(p.get("og_center", [0.5, 0.5])))
        path = f"/projects/{p['slug']}/"
        self.write(path, title=f"{p['title']} | {c['name']}", description=p.get("summary") or plain(p["body"]),
                   body=body, active="projects", image=og, image_alt=p.get("image_alt", p["title"]), og_type="article",
                   jsonld={"@context": "https://schema.org", "@graph": [
                       {"@type": "CreativeWork", "name": p["title"], "url": self.url + path,
                        "description": p.get("summary", ""), "image": self.url + og,
                        "author": {"@type": "Person", "name": c["name"], "url": self.url + "/"}},
                       {"@type": "BreadcrumbList", "itemListElement": [
                           {"@type": "ListItem", "position": 1, "name": "Projects", "item": self.url + "/#projects"},
                           {"@type": "ListItem", "position": 2, "name": p["title"], "item": self.url + path}]}]})

    def extras(self):
        out, c = self.out, self.cfg
        # Addresses from the first version of the site keep working.
        for old, new in [("about.html", "/writing/why-i-made-this/"), ("about/index.html", "/writing/why-i-made-this/"), ("writing/new/index.html", "/notes/new/"), ("projects.html", "/#projects"), ("art.html", "/art/")]:
            (out / old).parent.mkdir(parents=True, exist_ok=True)
            (out / old).write_text(self.redirect(new), encoding="utf-8")
        (out / "404.html").write_text(
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Not found | {esc(c["name"])}</title><meta name="robots" content="noindex">'
            f'<link rel="stylesheet" href="/style.css?v={self.css_version}"></head><body>'
            f'<nav class="top">{self.nav("")}</nav><main class="page narrow"><h2>Page not found</h2>'
            '<p>That page doesn\'t exist. <a href="/">Go to the homepage</a>.</p></main>'
            f'<footer>{self.footer()}</footer></body></html>\n',
            encoding="utf-8")
        (out / "favicon.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#fff"/>'
            '<text x="32" y="47" text-anchor="middle" font-family="Times New Roman,Times,serif" font-size="46" '
            'fill="#111">Y</text></svg>\n', encoding="utf-8")
        (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {self.url}/sitemap.xml\n", encoding="utf-8")
        # the theme colours, taken from the paintings (see art_palette)
        css = (SRC / "style.css").read_text(encoding="utf-8")
        pal = self.palette
        css = css.replace("/*PALETTE*/", f":root {{ --c1: {pal[0]}; --c2: {pal[1 % len(pal)]}; --c3: {pal[2 % len(pal)]}; }}")
        (out / "style.css").write_text(css, encoding="utf-8")
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        (out / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"  <url><loc>{self.url}{p}</loc><lastmod>{today}</lastmod></url>\n" for p in self.pages)
            + "</urlset>\n", encoding="utf-8")
        (out / ".nojekyll").write_text("", encoding="utf-8")


def build(out, drafts=False):
    out.mkdir(parents=True, exist_ok=True)
    for d in PAGE_DIRS:  # so a deleted project's page disappears too
        if (out / d).is_dir():
            shutil.rmtree(out / d)
    Site(out, drafts).build()


def serve(port=8000):
    out = ROOT / "_preview"
    script_mtime = Path(__file__).stat().st_mtime

    def stamp():
        return max(p.stat().st_mtime for d in (CONTENT, SRC) for p in d.rglob("*"))

    try:
        build(out, drafts=True)
    except (Exception, SystemExit) as e:  # serve anyway; the next save rebuilds
        print("Build failed:", e, flush=True)
    last = stamp()

    def watch():
        nonlocal last
        while True:
            time.sleep(1)
            if Path(__file__).stat().st_mtime != script_mtime:  # build.py itself changed: restart
                print("build.py changed, restarting", flush=True)
                os.execv(sys.executable, [sys.executable] + sys.argv)
            s = stamp()
            if s != last:
                last = s
                try:
                    build(out, drafts=True)
                except (Exception, SystemExit) as e:  # keep serving while a file is half-written, or a build stopped
                    print("Build failed:", e, flush=True)

    threading.Thread(target=watch, daemon=True).start()
    handler = partial(SimpleHTTPRequestHandler, directory=str(out))
    ThreadingHTTPServer.allow_reuse_address = True
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print(f"Preview at http://localhost:{port}  (Ctrl+C to stop)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 8000)
    else:
        build(ROOT)
