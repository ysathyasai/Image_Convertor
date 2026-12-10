from base64 import b64decode
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image, ImageCms
from PIL.PngImagePlugin import PngInfo
from streamlit.testing.v1 import AppTest

from image_tools import brightness, center_crop, crop, encode_preview, export, flip, grayscale, open_image, preview, resize, resize_to_fit, rotate

APP = Path(__file__).with_name("Image_Convertor.py")

# CC0 DisplayP3-v4.icc from saucecontrol/Compact-ICC-Profiles:
# https://github.com/saucecontrol/Compact-ICC-Profiles/blob/bdd84663061bc4ae95ca70decff54f581e27f702/profiles/DisplayP3-v4.icc
DISPLAY_P3 = b64decode(
    "AAAB4GxjbXMEIAAAbW50clJHQiBYWVogB+IAAwAUAAkADgAdYWNzcE1TRlQAAAAAc2F3c2N0cmwA"
    "AAAAAAAAAAAAAAAAAPbWAAEAAAAA0y1oYW5kwzc6zlf4VsuhS9h6V6sQYQAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAKZGVzYwAAAPwAAAAiY3BydAAAASAAAAAid3RwdAAAAUQAAAAUY2hh"
    "ZAAAAVgAAAAsclhZWgAAAYQAAAAUZ1hZWgAAAZgAAAAUYlhZWgAAAawAAAAUclRSQwAAAcAAAAAg"
    "Z1RSQwAAAcAAAAAgYlRSQwAAAcAAAAAgbWx1YwAAAAAAAAABAAAADGVuVVMAAAAGAAAAHABzAFAA"
    "MwAAbWx1YwAAAAAAAAABAAAADGVuVVMAAAAGAAAAHABDAEMAMAAAWFlaIAAAAAAAAPbWAAEAAAAA"
    "0y1zZjMyAAAAAAABDEIAAAXe///zJQAAB5MAAP2Q///7of///aIAAAPcAADAblhZWiAAAAAAAACD"
    "3wAAPb////+7WFlaIAAAAAAAAEq/AACxNwAACrlYWVogAAAAAAAAKDgAABEKAADIuXBhcmEAAAAA"
    "AAMAAAACZmkAAPKnAAANWQAAE9AAAApb"
)


def sample(size=(80, 60), color=(200, 30, 80, 0)):
    buffer = BytesIO()
    Image.new("RGBA", size, color).save(buffer, "PNG")
    return buffer.getvalue()


class ImageTests(unittest.TestCase):
    def test_formats_match_bytes_name_and_mime(self):
        image, _ = open_image(BytesIO(sample()))
        formats = {
            "JPEG": ("sample.jpg", "image/jpeg"),
            "PNG": ("sample.png", "image/png"),
            "BMP": ("sample.bmp", "image/bmp"),
            "GIF": ("sample.gif", "image/gif"),
            "WEBP": ("sample.webp", "image/webp"),
        }
        for fmt, (filename, mime) in formats.items():
            with self.subTest(fmt=fmt):
                result = export(image, "../sample.png", fmt)
                self.assertEqual((result.filename, result.mime), (filename, mime))
                with Image.open(BytesIO(result.data)) as decoded:
                    self.assertEqual((decoded.format, decoded.size), (fmt, (80, 60)))
                    self.assertEqual(decoded.convert("RGBA").getpixel((0, 0))[3], 255 if fmt in ("JPEG", "BMP") else 0)
                    if fmt in ("JPEG", "BMP"):
                        self.assertEqual(decoded.convert("RGB").getpixel((0, 0)), (255, 255, 255))

    def test_jpeg_and_bmp_keep_exact_white_matte_output(self):
        rgba = Image.new("RGBA", (5, 1))
        rgba.putdata([(30, 50, 90, alpha) for alpha in (0, 1, 127, 254, 255)])
        gray_alpha = Image.new("LA", (5, 1))
        gray_alpha.putdata([(80, alpha) for alpha in (0, 1, 127, 254, 255)])
        palette = Image.new("P", (2, 1))
        palette.putpalette([130, 40, 80, 10, 50, 90])
        palette.putdata([0, 1])
        palette.info["transparency"] = bytes([0, 255])
        for image in (rgba, gray_alpha, palette, Image.new("RGB", (5, 1), (130, 40, 80))):
            original = image.tobytes(), image.info.copy()
            # Reference: previous encoder uses a detached RGBA image and separate alpha mask.
            if image.has_transparency_data:
                copy = image.convert("RGBA")
                expected = Image.new("RGB", copy.size, "white")
                expected.paste(copy, mask=copy.getchannel("A"))
            else:
                expected = image.convert("RGB")
            for fmt in ("JPEG", "BMP"):
                with self.subTest(mode=image.mode, format=fmt), BytesIO() as reference:
                    options = {"quality": 85, "optimize": True} if fmt == "JPEG" else {}
                    expected.save(reference, fmt, **options)
                    result = export(image, "photo.png", fmt)
                    self.assertEqual(result.data, reference.getvalue())
                    with Image.open(BytesIO(result.data)) as decoded:
                        self.assertEqual((decoded.format, decoded.size), (fmt, image.size))
                        if fmt == "BMP" and image.has_transparency_data:
                            self.assertEqual(decoded.getpixel((0, 0)), (255, 255, 255))
                self.assertEqual((image.tobytes(), image.info), original)

    def test_webp_export_preserves_pixels_and_omits_metadata(self):
        pixels = [(201, 35, 89, 0), (4, 37, 225, 1), (100, 120, 140, 127), (132, 51, 204, 255)]
        image = Image.new("RGBA", (2, 2))
        image.putdata(pixels)
        exif = image.getexif()
        exif[315] = "Synthetic source metadata"
        image.info.update(exif=exif.tobytes(), icc_profile=DISPLAY_P3, xmp=b"<xmp>synthetic</xmp>")
        result = export(image, "photo.png", "WEBP")
        self.assertEqual((result.filename, result.mime, result.output_format, result.jpeg_quality),
                         ("photo.webp", "image/webp", "WEBP", None))
        self.assertEqual((result.data[:4], result.data[8:12]), (b"RIFF", b"WEBP"))
        with Image.open(BytesIO(result.data)) as decoded:
            self.assertEqual((decoded.format, decoded.size, decoded.n_frames), ("WEBP", (2, 2), 1))
            self.assertEqual(decoded.convert("RGBA").tobytes(), image.tobytes())
            self.assertFalse(decoded.getexif())
            self.assertFalse({"icc_profile", "xmp"} & decoded.info.keys())
        self.assertTrue(image.info.get("exif"))

    def test_webp_without_codec_is_not_silently_relabelled(self):
        with patch("image_tools.features.check", return_value=False):
            with self.assertRaisesRegex(ValueError, "does not support WebP"):
                export(Image.new("RGB", (3, 3)), "photo.png", "WEBP")

    def test_gif_has_a_fixed_alpha_cutoff_and_does_not_change_working_pixels(self):
        colors = [(180, 30, 60, alpha) for alpha in (0, 1, 64, 127, 128, 254, 255)]
        image = Image.new("RGBA", (len(colors), 1))
        image.putdata(colors)
        with Image.open(BytesIO(export(image, "edge.png", "GIF").data)) as gif:
            self.assertEqual(gif.n_frames, 1)
            pixels = [gif.convert("RGBA").getpixel((x, 0)) for x in range(len(colors))]
            self.assertEqual([pixel[3] for pixel in pixels], [0, 0, 0, 0, 255, 255, 255])
            self.assertEqual(pixels[4:], [(180, 30, 60, 255)] * 3)
        self.assertEqual([image.getpixel((x, 0)) for x in range(len(colors))], colors)

    def test_gif_keeps_opaque_colors_and_handles_all_transparent_images(self):
        for mode, color, expected_alpha in (
            ("RGB", (0, 0, 0), 255),
            ("RGBA", (0, 0, 0, 128), 255),
            ("RGBA", (30, 60, 90, 127), 0),
            ("LA", (60, 127), 0),
        ):
            with self.subTest(mode=mode, color=color):
                image = Image.new(mode, (5, 5), color)
                with Image.open(BytesIO(export(image, "one.png", "GIF").data)) as gif:
                    self.assertEqual("transparency" in gif.info, expected_alpha == 0)
                    pixel = gif.convert("RGBA").getpixel((0, 0))
                    self.assertEqual(pixel[3], expected_alpha)
                    if expected_alpha:
                        self.assertEqual(pixel[:3], color[:3])

    def test_gif_reserves_transparency_when_the_image_has_many_colors(self):
        image = Image.new("RGBA", (32, 32))
        image.putdata([(i % 256, i // 4, (i * 73) % 256, 0 if i % 31 == 0 else 255)
                       for i in range(1024)])
        with Image.open(BytesIO(export(image, "colors.png", "GIF").data)) as gif:
            alpha = gif.convert("RGBA").getchannel("A")
            self.assertEqual(alpha.tobytes(), image.getchannel("A").tobytes())
            self.assertLessEqual(len(gif.getcolors()), 256)

    def test_load_applies_exif_orientation_and_discards_source_metadata(self):
        original = Image.new("RGB", (9, 4))
        exif = original.getexif()
        exif[274] = 6
        exif[315] = "Source metadata"
        jpg = BytesIO()
        original.save(jpg, "JPEG", exif=exif)
        image, fmt = open_image(jpg)
        self.assertEqual((fmt, image.size), ("JPEG", (4, 9)))
        with Image.open(BytesIO(export(image, "camera.jpg", fmt).data)) as result:
            self.assertFalse(result.getexif())

    def test_load_keeps_palette_and_color_key_alpha_after_upload_closes(self):
        palette = Image.new("P", (2, 1))
        palette.putpalette([200, 10, 30, 10, 20, 30])
        palette.putdata([0, 1])
        keyed = Image.new("RGB", (2, 1), (200, 10, 30))
        keyed.putpixel((1, 0), (10, 20, 30))
        for original, transparency, expected_alpha in (
            (palette, bytes([40, 255]), 40),
            (keyed, (200, 10, 30), 0),
        ):
            with self.subTest(mode=original.mode), BytesIO() as upload:
                exif = original.getexif()
                exif[274] = 6
                original.save(upload, "PNG", transparency=transparency, exif=exif)
                image, fmt = open_image(upload)
                upload.close()
                self.assertEqual((image.mode, image.size, fmt), ("RGBA", (1, 2), "PNG"))
                self.assertEqual(image.info, {})
                with Image.open(BytesIO(export(image, "alpha.png", "PNG").data)) as result:
                    self.assertEqual(result.getpixel((0, 0)), (200, 10, 30, expected_alpha))
                    self.assertEqual(result.getpixel((0, 1)), (10, 20, 30, 255))

    def test_display_p3_is_converted_to_srgb_for_preview_and_png(self):
        # Independent reference: W3C CSS Color 4 conversion for Display P3
        # (180, 100, 70) maps to approximately (193, 95, 62) in sRGB.
        for mode, pixel in (("RGB", (180, 100, 70)), ("RGBA", (180, 100, 70, 128))):
            with self.subTest(mode=mode):
                source = BytesIO()
                original = Image.new(mode, (3, 2), pixel)
                exif = original.getexif()
                exif[274] = 6
                exif[315] = "Synthetic camera metadata"
                original.save(source, "PNG", icc_profile=DISPLAY_P3, exif=exif)
                image, fmt = open_image(source)
                self.assertEqual((image.mode, image.size, fmt), (mode, (2, 3), "PNG"))
                for measured, expected in zip(preview(image).getpixel((0, 0))[:3], (193, 95, 62)):
                    self.assertAlmostEqual(measured, expected, delta=2)
                self.assertEqual(image.getpixel((0, 0))[3:], pixel[3:])
                with Image.open(BytesIO(export(image, "wide.png", "PNG").data)) as result:
                    self.assertEqual(result.getpixel((0, 0)), image.getpixel((0, 0)))
                    self.assertNotIn("icc_profile", result.info)
                    self.assertFalse(result.getexif())

    def test_missing_srgb_and_invalid_profiles_leave_rgb_values_unchanged(self):
        srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        for profile in (None, srgb, b"not an ICC profile"):
            with self.subTest(profile=profile is not None):
                source = BytesIO()
                options = {"icc_profile": profile} if profile is not None else {}
                Image.new("RGB", (1, 1), (180, 100, 70)).save(source, "PNG", **options)
                image, _ = open_image(source)
                self.assertEqual(image.getpixel((0, 0)), (180, 100, 70))
                self.assertEqual(image.info, {})

    def test_operations_keep_alpha_and_reject_invalid_rectangles(self):
        image, _ = open_image(BytesIO(sample(color=(255, 0, 0, 128))))
        edited = crop(rotate(resize(image, 64, 50), 90), 5, 5, 25, 35)
        self.assertEqual(edited.size, (20, 30))
        self.assertEqual(grayscale(edited).getpixel((0, 0)), (76, 128))
        self.assertGreater(rotate(image, 45).width, image.width)
        with self.assertRaisesRegex(ValueError, "non-empty crop"):
            crop(edited, 5, 0, 5, 10)

    def test_brightness_scales_color_and_luminance_but_never_alpha(self):
        for mode, pixel, percent, expected in (
            ("RGBA", (100, 200, 30, 127), 200, (200, 255, 60, 127)),
            ("RGBA", (100, 200, 30, 0), 25, (25, 50, 8, 0)),
            ("LA", (33, 254), 150, (50, 254)),
            ("L", 77, 25, 19),
            ("RGB", (0, 80, 255), 200, (0, 160, 255)),
        ):
            with self.subTest(mode=mode, percent=percent):
                image = Image.new(mode, (1, 1), pixel)
                result = brightness(image, percent)
                self.assertEqual((result.mode, result.size, result.getpixel((0, 0))), (mode, (1, 1), expected))
                self.assertEqual(image.getpixel((0, 0)), pixel)
                self.assertIs(brightness(image, 100), image)
        with self.assertRaisesRegex(ValueError, "25 and 200"):
            brightness(Image.new("RGB", (1, 1)), 201)

    def test_center_crop_is_exact_centered_and_never_upscales(self):
        image = Image.new("RGBA", (27, 19))
        image.putdata([(x, y, 80, x + y) for y in range(19) for x in range(27)])
        for ratio, box in (((1, 1), (4, 0, 23, 19)),
                           ((4, 5), (7, 2, 19, 17)),
                           ((16, 9), (5, 5, 21, 14))):
            with self.subTest(ratio=ratio):
                wanted = image.crop(box)
                actual = center_crop(image, *ratio)
                self.assertEqual((actual.size, actual.mode, actual.tobytes()),
                                 (wanted.size, wanted.mode, wanted.tobytes()))
        exact = Image.new("L", (32, 18))
        self.assertIs(center_crop(exact, 16, 9), exact)
        with self.assertRaisesRegex(ValueError, "too small"):
            center_crop(Image.new("RGB", (8, 8)), 16, 9)

    def test_flip_of_a_single_pixel_axis_keeps_the_working_image(self):
        narrow = Image.new("RGBA", (1, 4), (10, 20, 30, 128))
        wide = Image.new("LA", (4, 1), (100, 128))
        self.assertIs(flip(narrow), narrow)
        self.assertIs(flip(wide, vertical=True), wide)

    def test_arbitrary_rotation_keeps_the_same_pixels_and_does_not_copy_rgba_first(self):
        image = Image.new("RGBA", (31, 17), (199, 35, 83, 128))
        image.putpixel((0, 2), (20, 40, 60, 0))
        before = image.tobytes()
        expected = image.convert("RGBA").rotate(29, Image.Resampling.BICUBIC, expand=True)
        real_convert = Image.Image.convert

        def track_convert(current, mode=None, *args, **kwargs):
            if current is image and mode == "RGBA":
                self.fail("Rotation should reuse the already RGBA source")
            return real_convert(current, mode, *args, **kwargs)

        with patch.object(Image.Image, "convert", track_convert):
            result = rotate(image, 29)
        self.assertEqual((result.mode, result.size, result.tobytes()),
                         (expected.mode, expected.size, expected.tobytes()))
        self.assertEqual(image.tobytes(), before)

        opaque = Image.new("RGB", (31, 17), (30, 70, 110))
        expected = opaque.convert("RGBA").rotate(29, Image.Resampling.BICUBIC, expand=True)
        result = rotate(opaque, 29)
        self.assertEqual((result.mode, result.size, result.tobytes()),
                         (expected.mode, expected.size, expected.tobytes()))

    def test_resize_to_fit_rounds_and_never_exceeds_the_box(self):
        for original, bounds, expected in (
            ((1000, 600), (800, 800), (800, 480)),
            ((600, 1000), (800, 800), (480, 800)),
            ((8, 5), (4, 9), (4, 3)),
            ((8192, 1), (2, 2), (2, 1)),
            ((1, 8192), (2, 2), (1, 2)),
            ((8192, 2), (4096, 8192), (4096, 1)),
            ((250, 100), (8192, 8192), (250, 100)),
        ):
            with self.subTest(original=original, bounds=bounds):
                image = Image.new("RGBA", original, (30, 60, 90, 128))
                result = resize_to_fit(image, *bounds)
                self.assertEqual((result.mode, result.size, result.getpixel((0, 0))[-1]),
                                 ("RGBA", expected, 128))
                if expected == original:
                    self.assertIs(result, image)
        with self.assertRaisesRegex(ValueError, "Resize bounds"):
            resize_to_fit(Image.new("RGB", (5, 5)), 8193, 2)

    def test_preview_keeps_existing_encoding_and_size(self):
        for mode, color, fmt in (
            ("L", 160, "JPEG"),
            ("RGB", (80, 120, 160), "JPEG"),
            ("RGBA", (80, 120, 160, 64), "PNG"),
            ("LA", (160, 64), "PNG"),
        ):
            with self.subTest(mode=mode):
                image = Image.new(mode, (1600, 1000), color)
                data, kind = encode_preview(image)
                with BytesIO() as previous:
                    preview(image).save(previous, fmt, quality=100)
                    self.assertEqual(data, previous.getvalue())
                with Image.open(BytesIO(data)) as rendered:
                    self.assertEqual((kind, rendered.format, rendered.size), (fmt, fmt, (960, 600)))
                    if mode in ("RGBA", "LA"):
                        self.assertEqual(rendered.getpixel((0, 0))[-1], 64)

    def test_limits_reject_large_decode_and_transformation(self):
        with self.assertRaisesRegex(ValueError, "12 megapixels"):
            open_image(BytesIO(sample((8193, 1))))
        image = Image.new("RGB", (1, 1))
        with self.assertRaisesRegex(ValueError, "12 megapixels"):
            resize(image, 8000, 8000)
        with self.assertRaisesRegex(ValueError, "12 megapixels"):
            rotate(Image.new("L", (4000, 3000)), 45)
        self.assertEqual(preview(Image.new("RGB", (1920, 1080))).size, (960, 540))

    def test_animated_png_is_rejected(self):
        buffer = BytesIO()
        first = Image.new("RGB", (5, 5), "black")
        first.save(buffer, "PNG", save_all=True, append_images=[Image.new("RGB", (5, 5), "white")])
        with self.assertRaisesRegex(ValueError, "still"):
            open_image(buffer)


class AppTests(unittest.TestCase):
    def start(self):
        return AppTest.from_file(str(APP)).run()

    def button(self, app, label):
        return next(button for button in app.button if button.label == label)

    def test_brightness_neutral_keeps_download_and_adjustment_is_undoable(self):
        app = self.start()
        app.file_uploader[0].upload("dark.png", sample(color=(33, 80, 143, 64)), "image/png").run()
        app.selectbox(key="edit_type").select("Brightness").run()
        self.button(app, "Prepare download").click().run()
        prepared = app.session_state.editor["download"]
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["download"], prepared)
        self.assertTrue(self.button(app, "Undo last edit").disabled)

        app.slider(key="brightness_percent").set_value(150)
        self.button(app, "Apply edit").click().run()
        self.assertFalse(app.download_button)
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as result:
            self.assertEqual((result.size, result.getpixel((0, 0))), ((80, 60), (50, 120, 215, 64)))
        self.button(app, "Undo last edit").click().run()
        self.assertFalse(app.download_button)
        self.assertEqual(app.session_state.editor["working"].getpixel((0, 0)), (33, 80, 143, 64))
        self.assertEqual(app.slider(key="brightness_percent").value, 100)
        self.assertFalse(app.exception)

    def test_original_preview_does_not_change_the_edit_or_download(self):
        import streamlit as st
        app = self.start()
        app.file_uploader[0].upload("compare.png", sample(), "image/png").run()
        app.number_input(key="resize_width").set_value(40)
        self.button(app, "Apply edit").click().run()
        self.button(app, "Prepare download").click().run()
        before = app.session_state.editor["download"]
        renders = []
        image_widget = st.image

        def capture(file, **kwargs):
            with Image.open(BytesIO(file.getvalue())) as displayed:
                renders.append((displayed.size, kwargs["caption"]))
            return image_widget(file, **kwargs)

        with patch("streamlit.image", side_effect=capture):
            app.toggle(key="show_original").set_value(True).run()
            self.assertEqual(renders[-1][0], (80, 60))
            self.assertIn("Original image", renders[-1][1])
            self.assertEqual(app.session_state.editor["working"].size, (40, 60))
            self.assertEqual(app.session_state.editor["download"], before)

            self.button(app, "Prepare download").click().run()
            with Image.open(BytesIO(app.session_state.editor["download"].data)) as result:
                self.assertEqual(result.size, (40, 60))

            app.number_input(key="resize_width").set_value(30)
            self.button(app, "Apply edit").click().run()
            self.assertFalse(app.toggle(key="show_original").value)
            self.assertEqual(renders[-1][0], (30, 60))
            self.assertFalse(app.download_button)
            self.button(app, "Undo last edit").click().run()
            self.assertEqual(renders[-1][0], (40, 60))
            app.toggle(key="show_original").set_value(True).run()
            self.button(app, "Reset to original").click().run()
            self.assertFalse(app.toggle)
            self.assertEqual(renders[-1][0], (80, 60))
            app.file_uploader[0].set_value(("compare.png", sample((40, 20)), "image/png")).run()
            self.assertFalse(app.toggle)
            self.assertEqual(renders[-1][0], (40, 20))
        self.assertFalse(app.exception)

    def test_crop_preset_uses_current_canvas_and_preserves_manual_crop(self):
        original = Image.new("RGBA", (11, 7))
        original.putdata([(x, y, x + y, 10 * (x + y)) for y in range(7) for x in range(11)])
        with BytesIO() as fixture:
            original.save(fixture, "PNG")
            source = fixture.getvalue()
        app = self.start()
        app.file_uploader[0].upload("crop.png", source, "image/png").run()
        app.selectbox(key="edit_type").select("Crop").run()
        self.assertEqual(app.selectbox(key="crop_preset").value, "Manual")
        left = next(item for item in app.number_input if item.label == "Left")
        left.set_value(1)
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (10, 7))
        self.button(app, "Prepare download").click().run()

        app.selectbox(key="crop_preset").select("Center 4:5").run()
        self.assertFalse(any(item.label == "Left" for item in app.number_input))
        self.button(app, "Apply edit").click().run()
        self.assertFalse(app.download_button)
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as decoded:
            self.assertEqual(decoded.size, (4, 5))
            self.assertEqual(decoded.tobytes(), original.crop((4, 1, 8, 6)).tobytes())
        self.button(app, "Undo last edit").click().run()
        self.assertEqual(app.session_state.editor["working"].tobytes(), original.crop((1, 0, 11, 7)).tobytes())
        self.button(app, "Prepare download").click().run()

        app.selectbox(key="crop_preset").select("Center 16:9").run()
        self.button(app, "Apply edit").click().run()
        self.assertIn("too small for an exact 16:9 crop", app.error[0].value)
        self.assertTrue(app.download_button)
        self.assertFalse(app.exception)

    def test_flip_both_directions_with_download_undo_and_reset(self):
        original = Image.new("RGBA", (3, 2))
        pixels = [(100 + i, 60, 10, 30 * i) for i in range(6)]
        original.putdata(pixels)
        with BytesIO() as fixture:
            original.save(fixture, "PNG")
            source = fixture.getvalue()
        app = self.start()
        app.file_uploader[0].upload("mirror.png", source, "image/png").run()
        self.button(app, "Prepare download").click().run()
        app.selectbox(key="edit_type").select("Flip").run()
        self.button(app, "Apply edit").click().run()
        self.assertFalse(app.download_button)
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as decoded:
            self.assertEqual((decoded.size, decoded.mode), ((3, 2), "RGBA"))
            self.assertEqual(decoded.tobytes(), b"".join(bytes(pixels[i]) for i in (2, 1, 0, 5, 4, 3)))
        app.selectbox(key="flip_direction").select("Top to bottom")
        self.button(app, "Apply edit").click().run()
        self.assertFalse(app.download_button)
        expected = b"".join(bytes(pixels[i]) for i in (5, 4, 3, 2, 1, 0))
        self.assertEqual(app.session_state.editor["working"].tobytes(), expected)
        self.button(app, "Undo last edit").click().run()
        expected = b"".join(bytes(pixels[i]) for i in (2, 1, 0, 5, 4, 3))
        self.assertEqual(app.session_state.editor["working"].tobytes(), expected)
        self.button(app, "Reset to original").click().run()
        self.assertEqual(app.session_state.editor["working"].tobytes(), original.tobytes())
        self.assertFalse(app.exception)

    def test_download_size_compares_actual_prepared_bytes_to_upload(self):
        image = Image.new("RGBA", (80, 60), (150, 60, 10, 128))
        with BytesIO() as source:
            metadata = PngInfo()
            metadata.add_text("Comment", "Synthetic padding for this test." * 64)
            image.save(source, "PNG", pnginfo=metadata)
            fixture = source.getvalue()

        app = self.start()
        app.file_uploader[0].upload("size.png", fixture, "image/png").run()

        def caption():
            return [item.value for item in app.caption if item.value.startswith("Original upload:")]

        self.assertEqual(caption(), [])
        self.button(app, "Prepare download").click().run()
        prepared = app.session_state.editor["download"]
        shrink = len(fixture) - len(prepared.data)
        self.assertGreater(shrink, 0)
        expected = f"Original upload: {len(fixture):,} bytes. This download is {shrink:,} bytes smaller."
        self.assertEqual(caption(), [expected])

        app.selectbox(key="output_format").select("WEBP").run()
        with patch("image_tools.features.check", return_value=False):
            self.button(app, "Prepare download").click().run()
        self.assertEqual(caption(), [expected])

        app.selectbox(key="output_format").select("BMP").run()
        self.assertEqual(caption(), [expected])
        self.button(app, "Prepare download").click().run()
        growth = len(app.session_state.editor["download"].data) - len(fixture)
        self.assertGreater(growth, 0)
        self.assertEqual(caption(), [
            f"Original upload: {len(fixture):,} bytes. This download is {growth:,} bytes larger."
        ])
        app.number_input(key="resize_width").set_value(35)
        self.button(app, "Apply edit").click().run()
        self.assertEqual(caption(), [])
        replacement = sample((80, 60))
        app.file_uploader[0].set_value(("size.png", replacement, "image/png")).run()
        self.assertEqual(caption(), [])
        self.button(app, "Prepare download").click().run()
        self.assertEqual(caption(), [f"Original upload: {len(replacement):,} bytes. This download is the same size."])
        self.assertFalse(app.exception)

    def test_failed_export_preserves_the_previous_file_until_edit_or_retry(self):
        app = self.start()
        app.file_uploader[0].upload("last-good.png", sample(), "image/png").run()
        self.button(app, "Prepare download").click().run()
        prepared = app.session_state.editor["download"]

        app.selectbox(key="output_format").select("WEBP").run()
        with patch("image_tools.features.check", return_value=False):
            self.button(app, "Prepare download").click().run()
        self.assertEqual(app.session_state.editor["download"], prepared)
        self.assertIn("previous PNG", app.error[0].value)
        self.assertFalse(app.warning)
        self.assertEqual(app.download_button[0].label, "Download last-good.png")

        self.button(app, "Prepare download").click().run()
        self.assertFalse(app.error)
        self.assertEqual(app.download_button[0].label, "Download last-good.webp")

        app.number_input(key="resize_width").set_value(35)
        self.button(app, "Apply edit").click().run()
        with patch("image_tools.features.check", return_value=False):
            self.button(app, "Prepare download").click().run()
        self.assertIn("Couldn't prepare WEBP", app.error[0].value)
        self.assertNotIn("previous", app.error[0].value)
        self.assertIsNone(app.session_state.editor["download"])
        self.assertFalse(app.download_button)
        self.assertFalse(app.exception)

    def test_webp_download_uses_a_matching_format_without_replacing_prepared_bytes_early(self):
        app = self.start()
        app.file_uploader[0].upload("image.png", sample(color=(150, 60, 10, 128)), "image/png").run()
        self.button(app, "Prepare download").click().run()
        png = app.session_state.editor["download"]
        app.selectbox(key="output_format").select("WEBP").run()
        self.assertTrue(app.warning)
        self.assertEqual(app.session_state.editor["download"].data, png.data)
        self.button(app, "Prepare download").click().run()
        self.assertFalse(app.warning)
        self.assertEqual(app.download_button[0].label, "Download image.webp")
        result = app.session_state.editor["download"]
        self.assertEqual((result.mime, result.jpeg_quality), ("image/webp", None))
        with Image.open(BytesIO(result.data)) as decoded:
            self.assertEqual(decoded.getpixel((0, 0)), (150, 60, 10, 128))
        self.assertFalse(app.exception)

    def test_fit_resize_exports_without_stretching_and_keeps_undo_on_no_op(self):
        app = self.start()
        app.file_uploader[0].upload("wide.png", sample((1000, 600), (50, 80, 120, 128)), "image/png").run()
        app.number_input(key="resize_width").set_value(800)
        app.number_input(key="resize_height").set_value(800)
        app.checkbox(key="resize_fit").set_value(True)
        self.button(app, "Apply edit").click().run()
        state = app.session_state.editor
        self.assertEqual(state["working"].size, (800, 480))
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as result:
            self.assertEqual((result.size, result.mode), ((800, 480), "RGBA"))
            self.assertEqual(result.getpixel((0, 0))[-1], 128)

        self.button(app, "Apply edit").click().run()
        self.assertTrue(app.download_button)
        self.assertFalse(self.button(app, "Undo last edit").disabled)
        self.button(app, "Undo last edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (1000, 600))

        app.checkbox(key="resize_fit").set_value(False)
        app.number_input(key="resize_width").set_value(800)
        app.number_input(key="resize_height").set_value(800)
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (800, 800))
        self.assertFalse(app.exception)

    def test_preview_encodes_only_when_the_working_image_changes(self):
        fixture = sample((1600, 1000), (150, 60, 10, 100))
        alternate = sample((1600, 1000), (10, 100, 150, 40))
        app = self.start()
        saves = []
        real_save = Image.Image.save

        def track_save(image, fp, format=None, **params):
            saves.append((image.size, format))
            return real_save(image, fp, format, **params)

        with patch.object(Image.Image, "save", track_save):
            app.file_uploader[0].upload("preview.png", fixture, "image/png").run()
            self.assertEqual(saves, [((960, 600), "PNG")])
            app.selectbox(key="output_format").select("JPEG").run()
            app.slider(key="jpeg_quality").set_value(65).run()
            self.assertEqual(saves, [((960, 600), "PNG")])
            self.button(app, "Prepare download").click().run()
            self.assertEqual(saves[-1], ((1600, 1000), "JPEG"))
            self.assertEqual(len(saves), 2)

            app.selectbox(key="edit_type").select("Rotate").run()
            self.button(app, "Apply edit").click().run()
            self.assertEqual(saves[-1], ((400, 640), "PNG"))
            self.button(app, "Undo last edit").click().run()
            self.assertEqual(len(saves), 3)
            self.button(app, "Apply edit").click().run()
            self.button(app, "Reset to original").click().run()
            self.assertEqual(saves[2:], [((400, 640), "PNG")] * 2)
            app.file_uploader[0].set_value(("preview.png", alternate, "image/png")).run()
            self.assertEqual(len(saves), 5)
            with Image.open(BytesIO(app.session_state.editor["preview"][0])) as rendered:
                self.assertEqual(rendered.size, (960, 600))
                self.assertAlmostEqual(rendered.getpixel((100, 100))[3], 40, delta=1)
            app.file_uploader[0].clear().run()
            self.assertEqual(app.session_state.editor, {})
            self.assertEqual(len(saves), 5)
            self.assertFalse(app.exception)

    def test_upload_resize_rotate_and_download_persist_across_reruns(self):
        app = self.start()
        self.assertTrue(app.info)
        app.file_uploader[0].upload("sample.png", sample(), "image/png").run()
        self.assertFalse(app.exception)
        app.number_input(key="resize_width").set_value(64)
        app.number_input(key="resize_height").set_value(50)
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (64, 50))

        app.selectbox(key="edit_type").select("Rotate").run()
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (50, 64))
        app.selectbox(key="output_format").select("JPEG").run()
        self.button(app, "Prepare download").click().run()
        app.slider(key="jpeg_quality").set_value(70).run()

        self.assertFalse(app.exception)
        self.assertEqual(app.download_button[0].label, "Download sample.jpg")
        result = app.session_state.editor["download"]
        self.assertEqual(result.mime, "image/jpeg")
        with Image.open(BytesIO(result.data)) as jpg:
            self.assertEqual((jpg.format, jpg.size), ("JPEG", (50, 64)))

        # Replacement resets the editor even if the new upload uses the same filename.
        app.file_uploader[0].set_value(("sample.png", sample((30, 20)), "image/png")).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.editor["working"].size, (30, 20))
        self.assertFalse(app.download_button)
        self.assertEqual(app.selectbox(key="output_format").value, "PNG")
        app.file_uploader[0].clear().run()
        self.assertEqual(app.session_state.editor, {})

    def test_prepared_download_labels_keep_the_actual_settings(self):
        app = self.start()
        app.file_uploader[0].upload("sample.png", sample(color=(50, 80, 110, 255)), "image/png").run()
        app.selectbox(key="output_format").select("JPEG").run()
        self.button(app, "Prepare download").click().run()
        prepared = app.session_state.editor["download"]
        expected = f"Prepared: JPEG, quality 85 ({len(prepared.data):,} bytes)"
        self.assertIn(expected, [caption.value for caption in app.caption])
        self.assertFalse(app.warning)

        app.slider(key="jpeg_quality").set_value(70).run()
        self.assertIn(expected, [caption.value for caption in app.caption])
        self.assertIn("Export settings changed", app.warning[0].value)
        self.assertEqual(app.session_state.editor["download"].data, prepared.data)
        app.slider(key="jpeg_quality").set_value(85).run()
        self.assertFalse(app.warning)

        app.selectbox(key="output_format").select("PNG").run()
        self.assertIn(expected, [caption.value for caption in app.caption])
        self.assertIn("Export settings changed", app.warning[0].value)
        self.assertEqual(app.download_button[0].label, "Download sample.jpg")
        self.assertEqual(app.session_state.editor["download"].data, prepared.data)

        self.button(app, "Prepare download").click().run()
        self.assertFalse(app.warning)
        new = app.session_state.editor["download"]
        self.assertEqual(app.download_button[0].label, "Download sample.png")
        self.assertIn(f"Prepared: PNG ({len(new.data):,} bytes)", [caption.value for caption in app.caption])
        with Image.open(BytesIO(new.data)) as decoded:
            self.assertEqual((decoded.format, decoded.size), ("PNG", (80, 60)))
        self.assertFalse(app.exception)

    def test_invalid_crop_and_reset_do_not_leave_stale_export(self):
        app = self.start()
        app.file_uploader[0].upload("sample.png", sample(), "image/png").run()
        app.selectbox(key="edit_type").select("Crop").run()
        next(widget for widget in app.number_input if widget.label == "Right").set_value(0)
        self.button(app, "Apply edit").click().run()
        self.assertIn("non-empty crop", app.error[0].value)
        self.assertEqual(app.session_state.editor["working"].size, (80, 60))
        next(widget for widget in app.number_input if widget.label == "Right").set_value(20)
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (20, 60))
        self.button(app, "Prepare download").click().run()
        self.assertTrue(app.download_button)
        self.button(app, "Reset to original").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (80, 60))
        self.assertFalse(app.download_button)
        self.assertFalse(app.exception)

    def set_invalid_crop(self, app):
        next(widget for widget in app.number_input if widget.label == "Left").set_value(12)
        next(widget for widget in app.number_input if widget.label == "Right").set_value(0)
        self.button(app, "Apply edit").click().run()
        self.assertIn("non-empty crop", app.error[0].value)
        self.assertEqual(app.session_state.editor["working"].size, (80, 60))

    def crop_bounds(self, app):
        return {widget.label: widget.value for widget in app.number_input}

    def test_same_size_replacement_drops_crop_draft_and_old_download(self):
        app = self.start()
        app.file_uploader[0].upload("same.png", sample(color=(10, 20, 30, 255)), "image/png").run()
        self.button(app, "Prepare download").click().run()
        old_id = app.session_state.editor["upload_id"]
        self.assertTrue(app.download_button)
        app.selectbox(key="edit_type").select("Crop").run()
        self.set_invalid_crop(app)
        app.run()
        self.assertEqual(self.crop_bounds(app), {"Left": 12, "Top": 0, "Right": 0, "Bottom": 60})
        self.assertTrue(app.download_button)

        replacement = (220, 180, 40, 255)
        app.file_uploader[0].set_value(("same.png", sample(color=replacement), "image/png")).run()
        self.assertNotEqual(app.session_state.editor["upload_id"], old_id)
        self.assertEqual(app.selectbox(key="edit_type").value, "Crop")
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        self.assertFalse(app.download_button)
        self.assertEqual(self.crop_bounds(app), {"Left": 0, "Top": 0, "Right": 80, "Bottom": 60})
        self.button(app, "Apply edit").click().run()
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as exported:
            self.assertEqual(exported.size, (80, 60))
            self.assertEqual(exported.convert("RGBA").getpixel((0, 0)), replacement)

    def test_reset_after_same_size_edit_clears_crop_draft(self):
        app = self.start()
        original = (10, 20, 30, 255)
        app.file_uploader[0].upload("sample.png", sample(color=original), "image/png").run()
        app.selectbox(key="edit_type").select("Grayscale").run()
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (80, 60))
        self.assertNotEqual(app.session_state.editor["working"].mode, "RGBA")
        app.selectbox(key="edit_type").select("Crop").run()
        self.set_invalid_crop(app)
        self.button(app, "Reset to original").click().run()
        self.assertFalse(app.error)
        self.assertFalse(app.download_button)
        self.assertEqual(app.session_state.editor["working"].getpixel((0, 0)), original)
        self.assertEqual(self.crop_bounds(app), {"Left": 0, "Top": 0, "Right": 80, "Bottom": 60})

    def test_undo_restores_only_previous_edit_and_invalidates_download(self):
        app = self.start()
        original = (100, 50, 20, 128)
        app.file_uploader[0].upload("undo.png", sample(color=original), "image/png").run()
        self.assertTrue(self.button(app, "Undo last edit").disabled)

        app.number_input(key="resize_width").set_value(32)
        app.number_input(key="resize_height").set_value(20)
        self.button(app, "Apply edit").click().run()
        intermediate = app.session_state.editor["working"].tobytes()
        app.selectbox(key="edit_type").select("Rotate").run()
        self.button(app, "Apply edit").click().run()
        self.assertEqual(app.session_state.editor["working"].size, (20, 32))
        self.assertFalse(self.button(app, "Undo last edit").disabled)

        app.slider(key="angle").set_value(0)
        self.button(app, "Apply edit").click().run()
        self.button(app, "Prepare download").click().run()
        self.assertTrue(app.download_button)
        self.button(app, "Undo last edit").click().run()
        working = app.session_state.editor["working"]
        self.assertEqual(working.size, (32, 20))
        self.assertEqual(working.tobytes(), intermediate)
        self.assertFalse(app.download_button)
        self.assertTrue(self.button(app, "Undo last edit").disabled)
        self.button(app, "Prepare download").click().run()
        with Image.open(BytesIO(app.session_state.editor["download"].data)) as result:
            self.assertEqual((result.size, result.getpixel((0, 0))), (working.size, working.getpixel((0, 0))))
        self.assertFalse(app.exception)

    def test_invalid_edit_keeps_undo_and_new_upload_or_reset_clears_it(self):
        app = self.start()
        app.file_uploader[0].upload("same.png", sample(), "image/png").run()
        app.selectbox(key="edit_type").select("Grayscale").run()
        self.button(app, "Apply edit").click().run()
        app.selectbox(key="edit_type").select("Crop").run()
        self.set_invalid_crop(app)
        self.assertFalse(self.button(app, "Undo last edit").disabled)
        self.button(app, "Reset to original").click().run()
        self.assertTrue(self.button(app, "Undo last edit").disabled)

        app.selectbox(key="edit_type").select("Grayscale").run()
        self.button(app, "Apply edit").click().run()
        self.assertFalse(self.button(app, "Undo last edit").disabled)
        app.file_uploader[0].set_value(("same.png", sample(color=(2, 4, 8, 255)), "image/png")).run()
        self.assertTrue(self.button(app, "Undo last edit").disabled)
        self.assertFalse(app.exception)

    def test_independent_sessions_can_export_the_same_filename(self):
        sessions = []
        for size in ((20, 30), (60, 70)):
            app = self.start()
            app.file_uploader[0].upload("same.png", sample(size), "image/png").run()
            self.button(app, "Prepare download").click().run()
            sessions.append(app)
        for app, size in zip(sessions, ((20, 30), (60, 70))):
            app.run()
            self.assertEqual(app.download_button[0].label, "Download same.png")
            with Image.open(BytesIO(app.session_state.editor["download"].data)) as decoded:
                self.assertEqual(decoded.size, size)

    def test_bad_upload_is_recoverable(self):
        app = self.start()
        app.file_uploader[0].upload("broken.png", b"not a picture", "image/png").run()
        self.assertTrue(app.error)
        self.assertFalse(app.exception)
        self.assertFalse(app.download_button)
        app.file_uploader[0].set_value(("fixed.png", sample(), "image/png")).run()
        self.assertFalse(app.error)
        self.assertEqual(app.session_state.editor["working"].size, (80, 60))


if __name__ == "__main__":
    unittest.main()
