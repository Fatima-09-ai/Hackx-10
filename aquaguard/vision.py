"""Photo handling: clean uploads, collect reviewer clues, blur faces, detect water.

Clues help a reviewer judge a photo; they are not proof.
"""
import io
import json
import math
import secrets
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageFilter, ImageOps

Image.MAX_IMAGE_PIXELS = 40_000_000
ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = ROOT / "model.joblib"
CARD_PATH = ROOT / "model_card.json"
SIZE = 128            # photos are shrunk to SIZE x SIZE for the model
MAX_SIDE = 1600       # stored photos are at most this many pixels wide or tall
SAME_PHOTO_GAP = 4    # fingerprints this close are treated as the same photo


class BadImage(ValueError):
    pass


# ---------------------------------------------------------------- geometry
def distance_m(lat1, lng1, lat2, lng2):
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6371000 * math.asin(math.sqrt(min(1, a)))


def _degrees(parts, ref):
    d, m, s = (float(x) for x in parts)
    value = d + m / 60 + s / 3600
    return -value if ref in ("S", "W") else value


# ------------------------------------------------------------ fingerprints
def dhash(img):
    """64-bit fingerprint that stays similar when a photo is resized or recompressed."""
    a = np.asarray(img.convert("L").resize((9, 8)), dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    return f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"


def hash_gap(a, b):
    return bin(int(a, 16) ^ int(b, 16)).count("1")


# ------------------------------------------------------------------ faces
_face_detector = False   # False = not loaded yet, None = OpenCV not available


def _detector():
    global _face_detector
    if _face_detector is False:
        try:
            import cv2
            path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            det = cv2.CascadeClassifier(str(path))
            _face_detector = None if det.empty() else det
        except Exception:  # OpenCV missing or broken: blurring is unavailable
            _face_detector = None
    return _face_detector


def face_blur_available():
    return _detector() is not None


def blur_faces(img):
    """Return (copy with faces blurred, number of faces) or (copy, None) if unavailable."""
    det = _detector()
    out = img.copy()
    if det is None:
        return out, None
    grey = np.asarray(img.convert("L"))
    faces = det.detectMultiScale(grey, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))
    for (x, y, w, h) in faces:
        pad = int(0.25 * max(w, h))
        box = (max(0, x - pad), max(0, y - pad),
               min(img.width, x + w + pad), min(img.height, y + h + pad))
        region = out.crop(box)
        # Pixelate, then blur: cannot be undone by sharpening.
        small = region.resize((max(1, region.width // 16), max(1, region.height // 16)))
        region = small.resize(region.size, Image.NEAREST).filter(ImageFilter.GaussianBlur(6))
        out.paste(region, box)
    return out, len(faces)


# ---------------------------------------------------------------- uploads
def to_rgb(img):
    img = ImageOps.exif_transpose(img)
    icc = img.info.get("icc_profile")
    if icc:
        try:
            img = ImageCms.profileToProfile(
                img, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return img.convert("RGB")


def save_upload(data, folder, lat=None, lng=None):
    """Re-encode an uploaded photo and save a private and a public (face-blurred) copy.

    Re-encoding drops EXIF (including GPS), comments and anything hidden in the file.
    Returns a dict: name, pub_name, hash, faces, clues (English text for reviewers).
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
            exif = img.getexif()
            clean = to_rgb(img)
    except Exception as exc:  # Pillow raises many types on hostile files
        raise BadImage("not a readable photo") from exc

    clues = []
    taken = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)
    try:
        age = (datetime.now() - datetime.strptime(str(taken), "%Y:%m:%d %H:%M:%S")).days
        clues.append(f"Photo is dated {age} day(s) ago." if age >= 0 else "Photo date is in the future.")
    except ValueError:
        clues.append("Photo has no date.")
    gps = exif.get_ifd(0x8825)
    try:
        if lat is None or lng is None:
            raise ValueError
        away = distance_m(_degrees(gps[2], gps[1]), _degrees(gps[4], gps[3]), lat, lng)
        clues.append(f"Photo GPS is {away / 1000:.1f} km from the reported place.")
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        clues.append("Photo has no GPS location.")

    clean.thumbnail((MAX_SIDE, MAX_SIDE))
    public, faces = blur_faces(clean)
    if faces is None:
        clues.append("Automatic face blurring is not installed: check the photo for faces yourself.")
    elif faces:
        clues.append(f"{faces} face(s) blurred in the public copy.")

    token = secrets.token_hex(16)
    folder = Path(folder)
    clean.save(folder / f"{token}.jpg", "JPEG", quality=85)
    public.save(folder / f"{token}_pub.jpg", "JPEG", quality=85)
    return {"name": f"{token}.jpg", "pub_name": f"{token}_pub.jpg",
            "hash": dhash(clean), "faces": faces, "clues": clues}


# ------------------------------------------------------------------ model
def features(img):
    """98 colour, edge and brightness numbers: 49 for the whole photo, 49 for its lower half."""
    small = img.convert("RGB").resize((SIZE, SIZE))
    hsv = np.asarray(small.convert("HSV"), dtype=np.float32)
    grey = np.asarray(small.convert("L"), dtype=np.float32) / 255
    out = []
    for part, g in ((hsv, grey), (hsv[SIZE // 2:], grey[SIZE // 2:])):
        for ch in range(3):
            out.extend(np.histogram(part[..., ch], bins=12, range=(0, 256), density=True)[0] * 100)
        gy, gx = np.gradient(g)
        mag, ang = np.hypot(gx, gy), np.arctan2(gy, gx)
        out.extend(np.histogram(ang, bins=8, range=(-np.pi, np.pi), weights=mag)[0] / g.size * 100)
        out.extend([g.mean(), g.std(), mag.mean(), mag.std(), (g > 0.85).mean()])
    return np.array(out, dtype=np.float32)


_model = None


def model_ready():
    return MODEL_PATH.exists()


def model_card():
    """Scores saved by train_model.py, or None."""
    try:
        return json.loads(CARD_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def detect_water(path):
    """Return (label, confidence) or (None, None) when no model has been trained.

    label is "water" or "no_water"; confidence is between 0.5 and 1.
    """
    global _model
    if not MODEL_PATH.exists():
        return None, None
    if _model is None:
        import joblib  # joblib files can run code: only load a model you trained yourself
        _model = joblib.load(MODEL_PATH)
    with Image.open(path) as img:
        p = float(_model.predict_proba([features(img)])[0][1])
    return ("water", p) if p >= 0.5 else ("no_water", 1 - p)
