# SPDX-License-Identifier: GPL-3.0-or-later
"""
Image attachments: load, downscale (to keep token cost sane) and encode images for the model.

Everything here touches ``bpy`` and must run on the main thread (operators do).
"""

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import uuid

import bpy

__all__ = (
    "IMAGE_EXTENSIONS", "TEMP_DIR", "AttachmentError", "from_file", "from_clipboard", "from_window", "cleanup",
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".exr", ".hdr"}
TEMP_DIR = os.path.join(tempfile.gettempdir(), "blender_chat_images")
_MAX_BYTES = 4_500_000  # Stay under the 5 MB per-image API limit.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class AttachmentError(RuntimeError):
    pass


def _est_tokens(width, height):
    """Anthropic's rule of thumb: tokens ~ width * height / 750."""
    return max(1, int(width * height / 750))


def _process(path, max_dim, display_name):
    os.makedirs(TEMP_DIR, exist_ok=True)
    out = os.path.join(TEMP_DIR, uuid.uuid4().hex + ".png")
    limit = int(max_dim)
    for _attempt in range(4):
        try:
            img = bpy.data.images.load(path, check_existing=False)
        except RuntimeError as ex:
            raise AttachmentError("Blender could not read this image: {!s}".format(ex)) from ex
        try:
            width, height = img.size
            if width == 0 or height == 0:
                raise AttachmentError("The image is empty.")
            scale = min(1.0, float(limit) / float(max(width, height)))
            if scale < 1.0:
                img.scale(max(1, int(width * scale)), max(1, int(height * scale)))
            width, height = img.size
            img.filepath_raw = out
            img.file_format = 'PNG'
            img.save()
        finally:
            bpy.data.images.remove(img)
        if os.path.getsize(out) <= _MAX_BYTES:
            break
        limit = int(limit * 0.75)  # Too many bytes: retry smaller.
    else:
        raise AttachmentError("The image is too large even after shrinking.")
    with open(out, "rb") as fh:
        data = base64.b64encode(fh.read()).decode("ascii")
    return {
        "id": uuid.uuid4().hex[:8],
        "name": display_name,
        "media_type": "image/png",
        "b64": data,
        "path": out,
        "width": width,
        "height": height,
        "tokens": _est_tokens(width, height),
    }


def from_file(path, max_dim):
    path = bpy.path.abspath(path)
    if not os.path.isfile(path):
        raise AttachmentError("File not found: {:s}".format(path))
    if os.path.splitext(path)[1].lower() not in IMAGE_EXTENSIONS:
        raise AttachmentError("Not an image file: {:s}".format(os.path.basename(path)))
    return _process(path, max_dim, os.path.basename(path))


def from_window(max_dim):
    if bpy.app.background:
        raise AttachmentError("Screenshots are not available in background mode.")
    os.makedirs(TEMP_DIR, exist_ok=True)
    raw = os.path.join(TEMP_DIR, "shot_" + uuid.uuid4().hex[:6] + ".png")
    try:
        bpy.ops.screen.screenshot(filepath=raw)
    except RuntimeError as ex:
        raise AttachmentError("Screenshot failed: {!s}".format(ex)) from ex
    try:
        return _process(raw, max_dim, "Blender window")
    finally:
        try:
            os.remove(raw)
        except OSError:
            pass


def _clipboard_image_file():
    """Write the clipboard image to a temp PNG and return its path, or None if there is no image."""
    os.makedirs(TEMP_DIR, exist_ok=True)
    target = os.path.join(TEMP_DIR, "clip_" + uuid.uuid4().hex[:6] + ".png")
    try:
        if os.name == "nt":
            # Plain concatenation: the script contains braces, so str.format() would choke on it.
            script = (
                "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
                "$i=[System.Windows.Forms.Clipboard]::GetImage(); "
                "if($i){$i.Save('" + target.replace("'", "''") + "',[System.Drawing.Imaging.ImageFormat]::Png)}"
            )
            subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True,
                           timeout=15, creationflags=_NO_WINDOW, check=False)
        elif sys.platform == "darwin" and shutil.which("pngpaste"):
            subprocess.run(["pngpaste", target], capture_output=True, timeout=15, check=False)
        elif shutil.which("wl-paste"):
            with open(target, "wb") as fh:
                subprocess.run(["wl-paste", "--type", "image/png"], stdout=fh, stderr=subprocess.DEVNULL,
                               timeout=15, check=False)
        elif shutil.which("xclip"):
            with open(target, "wb") as fh:
                subprocess.run(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"], stdout=fh,
                               stderr=subprocess.DEVNULL, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target
    if os.path.isfile(target):
        os.remove(target)
    return None


def from_clipboard(max_dim, text_clipboard=""):
    """Attach an image from the clipboard, or an image file whose path was copied as text."""
    raw = _clipboard_image_file()
    if raw:
        try:
            return _process(raw, max_dim, "Clipboard image")
        finally:
            try:
                os.remove(raw)
            except OSError:
                pass
    candidate = (text_clipboard or "").strip().strip('"').strip("'")
    if candidate and os.path.splitext(candidate)[1].lower() in IMAGE_EXTENSIONS and os.path.isfile(candidate):
        return from_file(candidate, max_dim)
    raise AttachmentError("No image on the clipboard. Copy an image (or an image file path) first.")


def cleanup(attachments):
    """Delete temp files for the given attachment dicts."""
    for att in attachments:
        try:
            os.remove(att.get("path", ""))
        except OSError:
            pass
