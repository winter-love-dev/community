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
