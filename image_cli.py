"""Convert one still image locally without starting a web server."""

import argparse
from os import fstat
from pathlib import Path
from stat import S_ISREG

from PIL import Image

from image_tools import MAX_UPLOAD_MB, OUTPUTS, export, open_image


SUFFIXES = {suffix: fmt for fmt, (suffix, _) in OUTPUTS.items()}
SUFFIXES[".jpeg"] = "JPEG"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Input still JPEG or PNG")
    parser.add_argument("destination", type=Path, help="New output path; the suffix chooses the format")
    parser.add_argument("--quality", type=int, help="JPEG quality from 10 to 100 (default: 85)")
    args = parser.parse_args(argv)
    fmt = SUFFIXES.get(args.destination.suffix.lower())
    if not fmt:
        parser.error("Output suffix must be one of: " + ", ".join(sorted(SUFFIXES)))
    if args.quality is not None and (fmt != "JPEG" or not 10 <= args.quality <= 100):
        parser.error("--quality is only for JPEG and must be between 10 and 100.")
    if not args.source.is_file():
        parser.error("Input must be an existing regular file.")
    if args.destination.exists():
        parser.error("Output already exists. Choose a new path.")

    try:
        with args.source.open("rb") as source:
            stat = fstat(source.fileno())
            if not S_ISREG(stat.st_mode) or stat.st_size > MAX_UPLOAD_MB * 1024 * 1024:
                raise ValueError(f"Input must be a regular file no larger than {MAX_UPLOAD_MB} MiB.")
            image, _ = open_image(source)
        # Complete decoding and encoding before creating the requested path.
        result = export(image, args.source.name, fmt, args.quality or 85)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else "Use a valid still JPEG or PNG within the limits."
        parser.exit(1, f"Could not convert image. {reason}\n")

    try:
        # Exclusive creation prevents overwriting even if a file appears after the check.
        with args.destination.open("xb") as destination:
            destination.write(result.data)
    except FileExistsError:
        parser.exit(1, "Output already exists. Choose a new path.\n")
    except OSError:
        parser.exit(1, "Could not write output. Check the destination folder and available space.\n")

    print(f"Saved {fmt} ({len(result.data):,} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
