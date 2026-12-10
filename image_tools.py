"""Decode, transform, and export pictures without writing to server files."""

from dataclasses import dataclass
from io import BytesIO
from math import ceil, cos, radians, sin
from pathlib import PurePosixPath

from PIL import Image, ImageCms, ImageOps, features

MAX_UPLOAD_MB = 20
MAX_SIDE = 8_192
MAX_PIXELS = 12_000_000

OUTPUTS = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "BMP": (".bmp", "image/bmp"),
    "GIF": (".gif", "image/gif"),
    "WEBP": (".webp", "image/webp"),
}


@dataclass(frozen=True)
class Export:
    data: bytes
    filename: str
    mime: str
    output_format: str
    jpeg_quality: int | None


def check_size(width, height):
    if not (1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE and width * height <= MAX_PIXELS):
        raise ValueError("Images must be at most 12 megapixels and 8,192 pixels per side.")


def normalize_rgb_profile(image, profile_bytes):
    """Transform RGB pixels to sRGB without changing alpha."""
    try:
        source_profile = ImageCms.ImageCmsProfile(BytesIO(profile_bytes))
        if source_profile.profile.xcolor_space.strip() != "RGB":
            return image
        srgb = ImageCms.createProfile("sRGB")
        rgb = image if image.mode == "RGB" else image.convert("RGB")
        converted = ImageCms.profileToProfile(rgb, source_profile, srgb, outputMode="RGB")
    except (OSError, ValueError, ImageCms.PyCMSError):
        # Unusable tags take the same path as untagged uploads.
        return image
    if image.mode == "RGBA":
        converted.putalpha(image.getchannel("A"))
    return converted


def open_image(upload):
    """Load a detached, upright still image; discard input metadata."""
    with Image.open(upload, formats=("JPEG", "PNG")) as source:
        check_size(*source.size)
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("Upload a still JPEG or PNG, not an animated image.")
        source_format = source.format
        # Avoid a full-size temporary copy before detaching the normalized pixels.
        ImageOps.exif_transpose(source, in_place=True)
        if source.has_transparency_data:
            image = source.convert("RGBA")
        elif source.mode in ("1", "L"):
            image = source.convert("L")
        else:
            image = source.convert("RGB")
        profile = source.info.get("icc_profile")
        if profile and source.mode in ("RGB", "RGBA", "RGBX", "P", "PA"):
            image = normalize_rgb_profile(image, profile)
        image.info.clear()
    return image, source_format


def preview(image):
    scale = min(1, 960 / image.width, 640 / image.height)
    if scale == 1:
        return image
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0)


def encode_preview(image):
    """Encode the bounded preview once per working image."""
    thumbnail = preview(image)
    output_format = "PNG" if thumbnail.has_transparency_data else "JPEG"
    with BytesIO() as buffer:
        thumbnail.save(buffer, output_format, quality=100)
        return buffer.getvalue(), output_format


def resize(image, width, height):
    check_size(width, height)
    return image.resize((width, height), Image.Resampling.LANCZOS)


def resize_to_fit(image, max_width, max_height):
    """Shrink to fit a bounding box without cropping or stretching."""
    if not (1 <= max_width <= MAX_SIDE and 1 <= max_height <= MAX_SIDE):
        raise ValueError("Resize bounds must be between 1 and 8,192 pixels per side.")
    width, height = image.size
    if width <= max_width and height <= max_height:
        return image

    # Round the scaled, non-limiting side to the nearest whole pixel.
    # Clamp very narrow results to one pixel instead of asking Pillow for zero.
    if max_width * height <= max_height * width:
        return resize(image, max_width, max(1, (height * max_width + width // 2) // width))
    return resize(image, max(1, (width * max_height + height // 2) // height), max_height)


def rotate(image, angle):
    angle %= 360
    if angle == 0:
        return image
    if angle in (90, 180, 270):
        return image.transpose(getattr(Image.Transpose, f"ROTATE_{angle}"))

    # Bound the expanded canvas before allocating it. The two extra pixels
    # allow for Pillow's rounding at the negative and positive corners.
    sine, cosine = abs(sin(radians(angle))), abs(cos(radians(angle)))
    width, height = image.size
    check_size(ceil(width * cosine + height * sine) + 2, ceil(width * sine + height * cosine) + 2)
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    return rgba.rotate(angle, Image.Resampling.BICUBIC, expand=True)


def flip(image, *, vertical=False):
    """Reflect pixels without resampling, retaining image size and alpha."""
    if (image.height if vertical else image.width) == 1:
        return image
    method = Image.Transpose.FLIP_TOP_BOTTOM if vertical else Image.Transpose.FLIP_LEFT_RIGHT
    return image.transpose(method)


def crop(image, left, top, right, bottom):
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("Choose a non-empty crop inside the current image.")
    return image.crop((left, top, right, bottom))


def center_crop(image, ratio_width, ratio_height):
    """Take the largest exact-ratio rectangle centered on the current canvas."""
    if ratio_width < 1 or ratio_height < 1:
        raise ValueError("Crop ratio must have positive sides.")
    scale = min(image.width // ratio_width, image.height // ratio_height)
    if scale == 0:
        raise ValueError(f"The current image is too small for an exact {ratio_width}:{ratio_height} crop.")
    width, height = scale * ratio_width, scale * ratio_height
    if (width, height) == image.size:
        return image
    left, top = (image.width - width) // 2, (image.height - height) // 2
    return crop(image, left, top, left + width, top + height)


def grayscale(image):
    gray = ImageOps.grayscale(image)
    if image.has_transparency_data:
        gray.putalpha(image.convert("RGBA").getchannel("A"))
    return gray


def brightness(image, percent):
    """Scale RGB or luminance values, leaving any alpha channel unchanged."""
    if not isinstance(percent, int) or not 25 <= percent <= 200:
        raise ValueError("Brightness must be between 25 and 200 percent.")
    if percent == 100:
        return image
    if image.mode not in ("L", "LA", "RGB", "RGBA"):
        raise ValueError("Brightness needs a grayscale or RGB working image.")
    values = [min(255, (value * percent + 50) // 100) for value in range(256)]
    # Pillow's point lookup table contains one 256-entry segment per band.
    table = [value for band in image.getbands()
             for value in (range(256) if band == "A" else values)]
    return image.point(table)


def gif_frame(image):
    """Map alpha to the GIF's one transparent palette entry."""
    if not image.has_transparency_data:
        return image.convert("RGB"), {}

    alpha = image.getchannel("A") if image.mode in ("RGBA", "LA") else image.convert("RGBA").getchannel("A")
    minimum, maximum = alpha.getextrema()
    if minimum >= 128:
        return image.convert("RGB"), {}
    if maximum < 128:
        # With no visible colors, there is nothing to quantize.
        return Image.new("P", image.size, 0), {"transparency": 0}

    mask = alpha.point([255] * 128 + [0] * 128)
    del alpha
    rgb = image.convert("RGB")
    # Hidden RGB values need not compete for palette entries.
    rgb.paste((0, 0, 0), (0, 0, *rgb.size), mask)
    frame = rgb.quantize(colors=255)
    palette = frame.getpalette()
    frame.putpalette(palette + [0] * (768 - len(palette)))
    frame.paste(255, (0, 0, *frame.size), mask)
    return frame, {"transparency": 255}


def export(image, source_name, output_format, quality=85):
    suffix, mime = OUTPUTS[output_format]
    stem = PurePosixPath(source_name.replace("\\", "/")).stem
    stem = "".join(c if c.isalnum() or c in " -_" else "_" for c in stem)[:90].strip(" .") or "image"
    options = {}
    if output_format in {"JPEG", "BMP"}:
        if image.has_transparency_data:
            rgba = image if image.mode == "RGBA" else image.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            # Pillow uses the alpha band directly when the mask is RGBA.
            rgb.paste(rgba, mask=rgba)
            image = rgb
        elif image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
    elif output_format == "GIF":
        image, options = gif_frame(image)
    elif output_format == "WEBP":
        if not features.check("webp"):
            raise ValueError("This Pillow build does not support WebP.")
        # Keep even the RGB values under fully transparent pixels.
        options.update(lossless=True, exact=True)

    if output_format == "JPEG":
        options.update(quality=quality, optimize=True)
    with BytesIO() as buffer:
        image.save(buffer, output_format, **options)
        return Export(buffer.getvalue(), stem + suffix, mime, output_format, options.get("quality"))
