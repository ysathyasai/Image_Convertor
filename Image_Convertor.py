"""Streamlit entry point for the Image Compressor and Converter."""

from io import BytesIO

import streamlit as st
from PIL import Image

from image_tools import MAX_SIDE, MAX_UPLOAD_MB, OUTPUTS, brightness, center_crop, crop, encode_preview, export, flip, grayscale, open_image, resize, resize_to_fit, rotate


CROP_PRESETS = {"Center 1:1": (1, 1), "Center 4:5": (4, 5), "Center 16:9": (16, 9)}


def operation_controls(image, *, crop_revision):
    operation = st.selectbox("Edit type", ("Resize", "Rotate", "Flip", "Crop", "Grayscale", "Brightness"), key="edit_type")
    preset = None
    if operation == "Crop":
        choice = st.selectbox("Crop mode", ("Manual", *CROP_PRESETS), key="crop_preset")
        preset = CROP_PRESETS.get(choice)
    with st.form("edit"):
        if operation == "Resize":
            width = st.number_input("Width", 1, MAX_SIDE, image.width, key="resize_width")
            height = st.number_input("Height", 1, MAX_SIDE, image.height, key="resize_height")
            fit = st.checkbox(
                "Fit within these dimensions", key="resize_fit",
                help="Treat width and height as maximums. Keep proportions without enlarging the image.",
            )
        elif operation == "Rotate":
            angle = st.slider("Counterclockwise rotation (degrees)", 0, 359, 90, key="angle")
        elif operation == "Flip":
            direction = st.selectbox("Flip direction", ("Left to right", "Top to bottom"), key="flip_direction")
        elif operation == "Crop" and preset is None:
            # A replacement or reset gets fresh bounds even at the same dimensions.
            bounds = f"{crop_revision}_{image.width}x{image.height}"
            left = st.number_input("Left", 0, image.width, key=f"left_{bounds}")
            top = st.number_input("Top", 0, image.height, key=f"top_{bounds}")
            right = st.number_input("Right", 0, image.width, image.width, key=f"right_{bounds}")
            bottom = st.number_input("Bottom", 0, image.height, image.height, key=f"bottom_{bounds}")
        elif operation == "Crop":
            st.caption("Keep the largest centered area with this exact aspect ratio.")
        elif operation == "Brightness":
            percent = st.slider("Brightness (%)", 25, 200, 100, key="brightness_percent")
        apply = st.form_submit_button("Apply edit", type="primary")
    if not apply:
        return None
    if operation == "Resize":
        if fit:
            return resize_to_fit(image, width, height)
        if (width, height) == image.size:
            return image
        return resize(image, width, height)
    if operation == "Rotate":
        return rotate(image, angle)
    if operation == "Flip":
        return flip(image, vertical=direction == "Top to bottom")
    if operation == "Crop":
        if preset is not None:
            return center_crop(image, *preset)
        if (left, top, right, bottom) == (0, 0, image.width, image.height):
            return image
        return crop(image, left, top, right, bottom)
    if operation == "Brightness":
        return brightness(image, percent)
    return image if image.mode in ("L", "LA") else grayscale(image)


def set_working(state, image):
    if image is state["original"] and "original_preview" in state:
        state["preview"] = state["original_preview"]
    else:
        state["preview"] = encode_preview(image)
    state["working"] = image
    st.session_state.pop("show_original", None)
    state["download"] = None


def restore_edit(state, undo):
    previous = state.pop("previous", None)
    image = previous if undo else state["original"]
    if image is not None:
        set_working(state, image)
        st.session_state["crop_revision"] += 1
        for key in ("resize_width", "resize_height", "angle", "brightness_percent"):
            st.session_state.pop(key, None)


def set_upload(state, uploaded):
    state.clear()
    state["upload_id"] = uploaded.file_id
    try:
        if uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise ValueError(f"Choose a file under {MAX_UPLOAD_MB} MB.")
        original, source_format = open_image(uploaded)
    except (OSError, Image.DecompressionBombError):
        state["error"] = "Couldn't read this image. Choose a valid still JPEG or PNG within the limits."
    except ValueError as error:
        state["error"] = str(error)
    else:
        state["original"] = original
        state["source_format"] = source_format
        set_working(state, original)
        state["original_preview"] = state["preview"]


def download_size_comparison(upload_bytes, download_bytes):
    difference = download_bytes - upload_bytes
    original = f"Original upload: {upload_bytes:,} bytes."
    if difference == 0:
        return f"{original} This download is the same size."
    direction = "larger" if difference > 0 else "smaller"
    return f"{original} This download is {abs(difference):,} bytes {direction}."


def main():
    st.set_page_config(page_title="Image Compressor and Converter")
    st.title("Image Compressor and Converter")
    st.caption("Edit a JPEG or PNG, then download the result in the format you need.")
    uploaded = st.file_uploader("Choose an image", type=("jpg", "jpeg", "png"), max_upload_size=MAX_UPLOAD_MB)
    state = st.session_state.setdefault("editor", {})
    st.session_state.setdefault("crop_revision", 0)
    if uploaded is None:
        state.clear()
        st.info("Upload a still JPEG or PNG to get started (up to 20 MB and 12 megapixels).")
        return
    if state.get("upload_id") != uploaded.file_id:
        set_upload(state, uploaded)
        st.session_state["crop_revision"] += 1
        for key in ("resize_width", "resize_height", "resize_fit", "angle", "flip_direction", "crop_preset", "brightness_percent", "output_format", "jpeg_quality"):
            st.session_state.pop(key, None)
    if "error" in state:
        st.error(state["error"])
        return

    actions = st.container()
    try:
        updated = operation_controls(state["working"], crop_revision=st.session_state["crop_revision"])
    except ValueError as error:
        st.error(str(error))
    else:
        if updated is not None and updated is not state["working"]:
            state["previous"] = state["working"]
            set_working(state, updated)

    with actions:
        st.button("Undo last edit", disabled="previous" not in state, on_click=restore_edit, args=(state, True))
        st.button(
            "Reset to original",
            disabled=state["working"] is state["original"],
            on_click=restore_edit,
            args=(state, False),
        )

    showing_original = state["working"] is not state["original"] and st.toggle(
        "Show original for comparison", key="show_original",
        help="Only changes the preview. Edits and downloads still use the current image.",
    )
    if showing_original:
        width, height = state["original"].size
        data, preview_format = state["original_preview"]
        caption = f"Original image: {width} × {height} (preview only)"
    else:
        width, height = state["working"].size
        data, preview_format = state["preview"]
        caption = f"Current image: {width} × {height}"
    with BytesIO(data) as rendered:
        st.image(rendered, caption=caption, width="content", output_format=preview_format)
    st.subheader("Export")
    output_format = st.selectbox(
        "Output format", tuple(OUTPUTS), index=tuple(OUTPUTS).index(state["source_format"]), key="output_format"
    )
    quality = 85
    if output_format == "JPEG":
        quality = st.slider("JPEG quality", 10, 100, 85, key="jpeg_quality")
        st.caption("JPEG uses a white background for transparent pixels. Lower quality can reduce file size.")
    elif output_format == "BMP":
        st.caption("BMP uses a white background for transparent pixels.")
    elif output_format == "GIF":
        st.caption("GIF keeps one frame, reduces colors, and rounds transparency to fully clear or opaque. Use PNG for smooth transparency.")
    elif output_format == "WEBP":
        st.caption("WebP uses lossless compression and keeps transparency. It may not be smaller than PNG.")
    export_failed = False
    if st.button("Prepare download", type="primary"):
        try:
            state["download"] = export(state["working"], uploaded.name, output_format, quality)
        except (OSError, ValueError):
            export_failed = True
            message = f"Couldn't prepare {output_format}. Try another format or resize the image."
            if previous := state["download"]:
                message += f" Your previous {previous.output_format} download is still available."
            st.error(message)
    if result := state["download"]:
        prepared_format = result.output_format
        if result.jpeg_quality is not None:
            prepared_format += f", quality {result.jpeg_quality}"
        size = len(result.data)
        st.caption(f"Prepared: {prepared_format} ({size:,} bytes)")
        st.caption(download_size_comparison(uploaded.size, size))
        selected_quality = quality if output_format == "JPEG" else None
        if not export_failed and (result.output_format, result.jpeg_quality) != (output_format, selected_quality):
            st.warning("Export settings changed. Select Prepare download to create a file with the new settings.")
        st.download_button(f"Download {result.filename}", result.data, result.filename, result.mime, on_click="ignore")
    st.caption("By Yejju Sathya Sai")


if __name__ == "__main__":
    main()
