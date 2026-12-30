"""EXT-CATALOG-01 C56. Release screenshots are independent of the installation file."""
import hashlib
from io import BytesIO
import re
import unicodedata


MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 4096
NAME = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(png|jpg|jpeg)")


def check_alt(alt):
    if (not isinstance(alt, str) or len(alt) > 200 or len(alt.splitlines()) > 1
            or not any(not c.isspace() and c not in "\u200b\u200c\u200d\u2060\ufeff" for c in alt)
            or any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in alt)):
        raise ValueError("image_alt")


def check_rows(rows):
    if not isinstance(rows, list) or len(rows) > 6:
        raise ValueError("images_count")


def clean_png(data):
    """Only image data and the defined numeric fields may enter the published file."""
    if len(data) < 33 or data[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
        return False
    depth, colour = data[24:26]
    # Significant bits and background colour depend on the IHDR colour type.
    channels = {0: (1, 2), 2: (3, 6), 3: (3, 1), 4: (2, 2), 6: (4, 6)}
    if colour not in channels or depth not in (1, 2, 4, 8, 16):
        return False
    bits, background = channels[colour]
    sizes = {b"gAMA": 4, b"cHRM": 32, b"pHYs": 9, b"sRGB": 1, b"sBIT": bits, b"bKGD": background}
    palette = 0
    seen = set()
    offset = 33
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        start = offset + 8
        offset += size + 12
        if offset > len(data):
            return False
        if kind == b"IEND":
            return not size and offset == len(data) and b"IDAT" in seen
        if kind == b"IDAT":
            if colour == 3 and not palette:
                return False
        elif kind in seen or b"IDAT" in seen:
            return False
        elif kind == b"PLTE":
            palette = size // 3
            if colour in (0, 4) or size % 3 or not 1 <= palette <= (1 << depth if colour == 3 else 256):
                return False
        elif kind == b"hIST":
            if not palette or size != 2 * palette:
                return False
        elif kind == b"tRNS":
            if colour == 3:
                if not 1 <= size <= palette:
                    return False
            elif size != {0: 2, 2: 6}.get(colour):
                return False
        elif size != sizes.get(kind):
            return False
        elif kind == b"bKGD" and colour == 3 and data[start] >= palette:
            return False
        elif kind == b"pHYs" and data[start + 8] > 1:
            return False
        elif kind == b"sRGB" and data[start] > 3:
            return False
        seen.add(kind)
    return False


# JPEG frame markers exclude DHT, the JPG extension marker and DAC.
FRAMES = frozenset(range(0xc0, 0xd0)) - {0xc4, 0xc8, 0xcc}
SEGMENTS = FRAMES | {0xc4, 0xcc, 0xda, 0xdb, 0xdc, 0xdd, 0xde, 0xdf, 0xe0, 0xee}


def clean_jpeg(data):
    """Only entropy data after SOS may contain unframed bytes. Progressive files have multiple scans."""
    if not data.startswith(b"\xff\xd8"):
        return False
    offset = 2
    scanning = saw_scan = False
    while offset < len(data):
        pos = data.find(b"\xff", offset) if scanning else offset
        if pos < 0 or data[pos] != 0xff:
            return False
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos == len(data):
            return False
        marker = data[pos]
        offset = pos + 1
        if marker == 0xd9:
            return saw_scan and offset == len(data)
        if scanning and (marker == 0 or 0xd0 <= marker <= 0xd7):
            continue
        if marker not in SEGMENTS:
            return False
        length = int.from_bytes(data[offset:offset + 2], "big")
        if length < 2 or offset + length > len(data):
            return False
        payload = data[offset + 2:offset + length]
        if marker == 0xe0:  # fixed JFIF header, no thumbnail
            if len(payload) != 14 or not payload.startswith(b"JFIF\0") or payload[-2:] != b"\0\0":
                return False
        elif marker == 0xee:  # Adobe colour transform
            if len(payload) != 12 or not payload.startswith(b"Adobe"):
                return False
        elif marker in FRAMES or marker == 0xde:
            if length < 8 or length != 8 + 3 * payload[5]:
                return False
        elif marker == 0xda:
            if length < 6 or length != 6 + 2 * payload[0]:
                return False
            saw_scan = True
        elif marker in (0xdc, 0xdd, 0xdf) and length != (3 if marker == 0xdf else 4):
            return False
        scanning = marker == 0xda
        offset += length
    return False


def dimensions(data, name):
    # Only the read-only scanner decodes untrusted assets.
    from PIL import Image
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("image_size")
    formats = ["PNG"] if name.endswith(".png") else ["JPEG"]
    try:
        with Image.open(BytesIO(data), formats=formats) as image:
            if (not all(0 < n <= MAX_SIDE for n in image.size)
                    or getattr(image, "is_animated", False)):
                raise ValueError("image_dimensions")
            if not (clean_png(data) if image.format == "PNG" else clean_jpeg(data)):
                raise ValueError("image_metadata")
            image.verify()
        with Image.open(BytesIO(data), formats=formats) as image:
            image.load()
            if (image.getexif() or getattr(image, "text", None)
                    or set(image.info) & {"exif", "xmp", "comment", "photoshop"}
                    or any(tag in ("APP1", "APP13", "COM") for tag, _ in getattr(image, "applist", ()))):
                raise ValueError("image_metadata")
            return image.size
    except (Image.DecompressionBombError, SyntaxError, OSError) as error:
        raise ValueError("image_decode") from error


def collect(repo, release, rows, read):
    check_rows(rows)
    result = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"file", "alt"}:
            raise ValueError("image_fields")
        name = row["file"]
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("image_name")
        check_alt(row["alt"])
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", release["tag"]) or release["tag"] in (".", ".."):
            raise ValueError("image_release")
        url = release["assets"].get(name)
        if url != "https://github.com/%s/releases/download/%s/%s" % (repo, release["tag"], name):
            raise ValueError("image_release")
        data = read(url, MAX_BYTES + 1)
        width, height = dimensions(data, name)
        result.append(dict(url=url, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                           width=width, height=height, alt=row["alt"]))
    return result


def validate(repo, release):
    rows = release.get("images", [])
    check_rows(rows)
    if not rows:
        return
    prefix = release["url"].rsplit("/", 1)[0] + "/"
    if not re.fullmatch(r"https://github\.com/" + re.escape(repo) + r"/releases/download/[\w.-]+/", prefix):
        raise ValueError("image_release")
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"url", "sha256", "size", "width", "height", "alt"}:
            raise ValueError("image_fields")
        url = row["url"]
        if not isinstance(url, str) or not url.startswith(prefix) or not NAME.fullmatch(url[len(prefix):]):
            raise ValueError("image_release")
        check_alt(row["alt"])
        if not isinstance(row["sha256"], str) or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
            raise ValueError("image_hash")
        for key, limit in (("size", MAX_BYTES), ("width", MAX_SIDE), ("height", MAX_SIDE)):
            if type(row[key]) is not int or not 0 < row[key] <= limit:
                raise ValueError("image_" + key)
