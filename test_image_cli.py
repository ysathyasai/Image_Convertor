import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from image_tools import MAX_UPLOAD_MB, export, open_image


CLI = Path(__file__).with_name("image_cli.py").resolve()


class CliTests(unittest.TestCase):
    def run_cli(self, *args, cwd):
        return subprocess.run(
            [sys.executable, str(CLI), *(str(arg) for arg in args)],
            cwd=cwd, capture_output=True, text=True, timeout=15,
        )

    def test_converts_local_unicode_paths_and_shares_export_behavior(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "Sāi garden.png"
            original = Image.new("RGBA", (7, 5), (119, 32, 95, 115))
            exif = original.getexif()
            exif[274] = 6
            exif[315] = "Synthetic metadata"
            original.save(source, exif=exif)
            original_bytes = source.read_bytes()
            normalized, _ = open_image(BytesIO(original_bytes))
            for name, fmt, rest, quality in (
                ("Converted image.WEBP", "WEBP", (), 85),
                ("Converted image.jpeg", "JPEG", ("--quality", "55"), 55),
            ):
                with self.subTest(fmt=fmt):
                    output = folder / name
                    result = self.run_cli(source.name, output.name, *rest, cwd=folder)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_bytes(), export(normalized, source.name, fmt, quality).data)
                    with Image.open(output) as image:
                        self.assertEqual((image.format, image.size), (fmt, (5, 7)))
                        self.assertFalse(image.getexif())
            self.assertEqual(source.read_bytes(), original_bytes)

    def test_does_not_overwrite_input_or_existing_destination(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.png"
            Image.new("RGB", (5, 5), (8, 13, 21)).save(source)
            original = source.read_bytes()
            existing = folder / "existing.png"
            existing.write_bytes(b"keep this")
            for output in (source, existing):
                result = self.run_cli(source, output, cwd=folder)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Output already exists", result.stderr)
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(existing.read_bytes(), b"keep this")

    def test_rejected_inputs_and_settings_do_not_create_output(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            good = folder / "ok.png"
            Image.new("RGB", (5, 5)).save(good)
            invalid = folder / "invalid.png"
            invalid.write_bytes(b"not an image")
            large = folder / "too large.png"
            with large.open("wb") as buffer:
                buffer.truncate(MAX_UPLOAD_MB * 1024 * 1024 + 1)
            for source, ext, options, error in (
                (good, ".xyz", (), "Output suffix"),
                (good, ".png", ("--quality", "85"), "--quality is only for JPEG"),
                (good, ".jpg", ("--quality", "1"), "between 10 and 100"),
                (invalid, ".png", (), "Could not convert image"),
                (large, ".png", (), "20 MiB"),
            ):
                with self.subTest(source=source.name, ext=ext, options=options):
                    output = folder / ("new" + ext)
                    result = self.run_cli(source, output, *options, cwd=folder)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stderr)
                    self.assertFalse(output.exists())
                    self.assertNotIn("Traceback", result.stderr)
