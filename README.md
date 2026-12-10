# Image Compressor and Converter

A Streamlit editor by Yejju Sathya Sai. Upload a still JPEG or PNG, stack edits on one working image, and download the result as JPEG, PNG, BMP, GIF, or lossless WebP.

## Run locally

With Python 3.11 or newer:

```bash
git clone https://github.com/ysathyasai/Image_Convertor.git
cd Image_Convertor
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` for Bash or `.\.venv\Scripts\Activate.ps1` for PowerShell. Then run:

```bash
python -m pip install -r requirements.txt
python -m streamlit run Image_Convertor.py --server.address 127.0.0.1
```

Open the local address printed by Streamlit.

## Convert from the terminal

With the same virtual environment active, run the following in PowerShell or Bash. No Streamlit server is needed.

```text
python image_cli.py "source photo.png" "converted photo.webp"
python image_cli.py "source photo.png" "converted photo.jpg" --quality 75
```

This converts one still JPEG or PNG using the same size, color, and metadata rules as the editor. The output suffix chooses the format. JPEG quality is optional; WebP output is lossless. Choose a new filename in an existing folder: the command will not overwrite a file, including the input.

## Edit and export

1. Upload a still JPEG or PNG up to 20 MB, 12 megapixels, and 8,192 pixels on either side.
2. Choose **Resize**, **Rotate**, **Flip**, **Crop**, **Grayscale**, or **Brightness**, set the controls, and select **Apply edit**. Edits build on the current image. **Undo last edit** restores one step; **Reset to original** starts over. Use **Show original for comparison** to inspect the original without touching edits or downloads. In Resize, enable **Fit within these dimensions** to use width and height as maximums without stretching, cropping, or enlarging. Leave it unchecked for exact dimensions. Flip mirrors left to right or top to bottom without resampling. Crop offers manual coordinates and centered 1:1, 4:5, and 16:9 presets. Presets keep the largest exact-ratio rectangle on the current canvas, without upscaling. Brightness scales color or grayscale values from 25% to 200% without changing transparency; 100% leaves the image untouched. Rotation expands the canvas to avoid clipping, within the image limits.
3. Choose an export format and select **Prepare download**. For compression, choose JPEG and lower its quality. The prepared download shows its actual size and how it compares with the original upload; it may be larger. Use PNG or lossless WebP to keep full transparency; JPEG and BMP use a white background, and GIF reduces the palette and rounds alpha to fully transparent below 128 or opaque at 128 and above (out of 255).

Pillow applies camera orientation before editing and converts supported embedded RGB profiles (such as Display P3) to sRGB before stripping source metadata. Untagged images and images with malformed or unsupported profiles keep the standard decode behavior. Exports do not include the original profile or camera metadata. The preview is capped at 960 × 640, but the export uses the working image at full resolution. The app does not write uploads or exports to a shared directory. Hosting it remotely sends images to the Streamlit host; run it locally for images you don't want to send elsewhere.

## Verify

[GitHub Actions](.github/workflows/python-tests.yml) runs the suite on Linux with Python 3.11 and Windows with Python 3.12 for pull requests and pushes to `main`. It uses synthetic images and does not launch a deployed app. Run the same suite locally after installing the requirements:

```bash
python -m unittest -v
```

Tests cover image formats, the uploader/edit/download flow through Streamlit AppTest, and the CLI using real subprocesses in temporary folders. A separate startup smoke launches Streamlit on loopback, checks its health response and serves the HTML shell, then stops it. It does not open a browser, upload any images to a server, or verify a deployment.

Run just the startup check with `python -m unittest -v test_app_startup`.

[Apache License 2.0](LICENSE)
