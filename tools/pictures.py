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
    """Check the original file, including private chunks Pillow discards and bytes after IEND."""
    # Pixel data, palette, transparency and numeric colour or density information only.
    permitted = {b"IHDR", b"IDAT", b"PLTE", b"tRNS", b"gAMA", b"cHRM", b"pHYs", b"sRGB",
                 b"sBIT", b"bKGD", b"hIST"}
    offset = 8
    while offset + 12 <= len(data):
        size = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        offset += size + 12
        if kind == b"IEND":
            return not size and offset == len(data)
        if kind not in permitted:
            return False
    return False


def clean_jpeg(data):
    """Skip segment payloads and entropy-coded bytes. A second picture after EOI is still private."""
    offset = 2
    while offset < len(data):
        pos = data.find(b"\xff", offset)
        if pos < 0:
            return False
        while pos < len(data) and data[pos] == 0xff:
            pos += 1
        if pos == len(data):
            return False
        marker = data[pos]
        offset = pos + 1
        if marker == 0xd9:
            return offset == len(data)
        if marker in (0, 1) or 0xd0 <= marker <= 0xd7:  # stuffed byte, TEM or restart
            continue
        length = int.from_bytes(data[offset:offset + 2], "big")
        if length < 2 or offset + length > len(data):
            return False
        if 0xe0 <= marker <= 0xef or marker == 0xfe:
            payload = data[offset + 2:offset + length]
            # Keep the fixed JFIF header without a thumbnail and Adobe colour transform.
            jfif = marker == 0xe0 and len(payload) == 14 and payload.startswith(b"JFIF\0") and payload[-2:] == b"\0\0"
            adobe = marker == 0xee and len(payload) == 12 and payload.startswith(b"Adobe")
            if not (jfif or adobe):
                return False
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
