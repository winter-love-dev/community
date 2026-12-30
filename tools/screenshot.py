"""EXT-CATALOG-01 C56. Prepare one local screenshot and print its release entry."""
import argparse
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageOps
import pictures


def rectangle(value):
    try:
        coords = tuple(map(int, value.split(",")))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected left,top,right,bottom in pixels") from exc
    if len(coords) != 4:
        raise argparse.ArgumentTypeError("expected left,top,right,bottom in pixels")
    return coords


def prepare(source, output, alt, *, rights=False, hide=(), excluded=None, lang="en"):
    if not rights:
        raise ValueError("confirm your right to publish all visible content")
    if not output.name.endswith(".png") or not pictures.NAME.fullmatch(output.name):
        raise ValueError("use a plain PNG output name such as detail.png")
    if not alt.strip():
        raise ValueError("describe the visible result")
    if excluded is not None:
        if not excluded.strip():
            raise ValueError("name the excluded media without a private path")
        label = "개인 미디어 예시 · 미포함" if lang == "ko" else "Personal media example · Excluded"
        alt = f"{alt} · {label} ({excluded})"
    pictures.check_alt(alt)
    with source.open("rb") as stream:
        data = stream.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise ValueError("choose an input up to 16 MiB")
    with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as frame:
        if getattr(frame, "is_animated", False) or max(frame.size) > pictures.MAX_SIDE:
            raise ValueError("choose a static screenshot up to 4096 pixels per side")
        pixels = ImageOps.exif_transpose(frame).convert("RGBA")
    public = Image.new("RGB", pixels.size, "white")
    public.paste(pixels, mask=pixels.getchannel("A"))
    for left, top, right, bottom in hide:
        if not (0 <= left < right <= public.width and 0 <= top < bottom <= public.height):
            raise ValueError("each mask must cover a rectangle inside the oriented image")
        public.paste((0, 0, 0), (left, top, right, bottom))
    buffer = BytesIO()
    public.save(buffer, format="PNG", optimize=True)
    payload = buffer.getvalue()
    pictures.dimensions(payload, output.name)
    with output.open("xb") as stream:
        stream.write(payload)
    return {"file": output.name, "alt": alt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--alt", required=True)
    parser.add_argument("--hide", type=rectangle, action="append", default=[], metavar="LEFT,TOP,RIGHT,BOTTOM")
    parser.add_argument("--confirm-rights", dest="rights", required=True, action="store_true")
    parser.add_argument("--excluded", help="Name personal media visible only in this example")
    parser.add_argument("--lang", choices=["en", "ko"], default="en")
    args = parser.parse_args()
    try:
        row = prepare(**vars(args))
    except (OSError, Image.DecompressionBombError):
        parser.error("cannot read the screenshot or create the public copy. Check the input and choose a new output file")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({"images": [row]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
