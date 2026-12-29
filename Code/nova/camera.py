"""Camera capture using OpenCV (`cv2`).

Easy functions in this file:
    Camera_start()                 -> open the webcam now (also cleans old files)
    Camera_capture_jpeg_bytes()    -> take photo in RAM (returns bytes, no file)
    Camera_capture_base64()        -> take photo in RAM (returns base64 string)
    Camera_capture(path=None)      -> save one picture and return its Path
    Camera_save_data(data)         -> save a base64 image (e.g. to keep a copy)
    Camera_stop()                  -> release the webcam
    Camera_status()                -> dictionary with camera info

Only explicitly saved photos (Camera_capture / Camera_save_data) touch disk.
Auto-named `capture-*` files in Code/captures/ are automatically deleted once
older than NOVA_CAPTURE_MAX_AGE (default 3600s) or beyond NOVA_CAPTURE_KEEP
newest files (default 20). Files you save under your own custom name are kept.

OpenCV is imported only when the camera is used, so Nova still runs if
`opencv-python` or a webcam is not installed.
"""

import atexit
import base64
import binascii
import threading
import time
from pathlib import Path

from . import config

# Protect the shared webcam handle so two requests do not read it at once.
_lock = threading.Lock()
_camera = None
_camera_index = None
_last_cleanup = 0.0

MAX_IMAGE_BYTES = 15 * 1024 * 1024  # 15 MB per image is plenty for snapshots


def _load_cv2():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "OpenCV is not installed. Install it with: "
            "python -m pip install opencv-python"
        ) from exc
    return cv2


def _opencv_installed():
    try:
        _load_cv2()
        return True
    except RuntimeError:
        return False


def _open_capture(cv2, index):
    # CAP_DSHOW opens faster on Windows; fall back to default backend.
    camera = cv2.VideoCapture(index, getattr(cv2, "CAP_DSHOW", 0))
    if not camera.isOpened():
        camera.release()
        camera = cv2.VideoCapture(index)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError(
            f"Could not open camera {index}. Check that a webcam is connected "
            "and not already in use by another app."
        )
    return camera


def _ensure_capture(index=None):
    """Open the webcam once and reuse it."""
    global _camera, _camera_index
    cv2 = _load_cv2()
    if index is None:
        index = config.CAMERA_INDEX
    index = int(index)
    with _lock:
        if (
            _camera is None
            or _camera_index != index
            or not _camera.isOpened()
        ):
            if _camera is not None:
                try:
                    _camera.release()
                except Exception:
                    pass
            camera = _open_capture(cv2, index)
            # Warm-up frames help webcams adjust auto-exposure before capture.
            for _ in range(5):
                camera.read()
                time.sleep(0.05)
            _camera = camera
            _camera_index = index
        return _camera


def _default_capture_path(extension=".jpg"):
    """Return a new unique file path in Code/captures/."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = f"{int(time.time() * 1000) % 1000:03d}"
    candidate = config.CAPTURES_DIR / f"capture-{stamp}-{suffix}{extension}"
    counter = 1
    while candidate.exists():
        candidate = config.CAPTURES_DIR / (
            f"capture-{stamp}-{suffix}-{counter}{extension}"
        )
        counter += 1
    return candidate


def _cleanup_captures():
    """Delete old/excess auto-named `capture-*` files in Code/captures/.

    Only Nova-generated names (`capture-*` with .jpg/.jpeg/.png) are managed;
    custom-named photos in the same folder are never touched.
    """
    folder = Path(config.CAPTURES_DIR)
    try:
        if not folder.is_dir():
            return
        now = time.time()
        max_age = int(config.CAPTURE_MAX_AGE)
        keep = int(config.CAPTURE_KEEP)
    except (OSError, ValueError):
        return

    managed = []
    try:
        for entry in folder.iterdir():
            if not entry.is_file():
                continue
            if not entry.name.startswith("capture-"):
                continue
            if entry.suffix.lower() not in (".jpg", ".jpeg", ".png"):
                continue
            try:
                mtime = entry.stat().st_mtime
            except OSError:
                continue
            if max_age > 0 and now - mtime > max_age:
                try:
                    entry.unlink()
                except OSError:
                    pass
            else:
                managed.append((mtime, entry))
    except OSError:
        return

    # Keep the newest `keep` files, delete the rest.
    managed.sort(key=lambda item: item[0], reverse=True)
    limit = max(0, keep)
    for _mtime, old_file in managed[limit:]:
        try:
            old_file.unlink()
        except OSError:
            pass


def decode_base64_image(data):
    """Decode a base64 string (or data:image/...;base64,... URL) to raw bytes."""
    text = str(data or "").strip()
    if text.startswith("data:"):
        header, sep, payload = text.partition(",")
        if not sep or "base64" not in header.lower():
            raise RuntimeError("Invalid image data URL.")
        text = payload
    # Allow whitespace/newlines in base64 payloads.
    text = "".join(text.split())
    if not text:
        raise RuntimeError("Empty image data.")
    if len(text) > MAX_IMAGE_BYTES * 2:
        raise RuntimeError("Image is too large (maximum 15 MB).")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError("Image data is not valid base64.") from exc
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise RuntimeError("Image data is empty or too large.")
    return raw


def image_extension(raw):
    """Return a file extension for a JPEG or PNG byte string, or raise."""
    if raw.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    raise RuntimeError("Only JPEG or PNG images are supported.")


def _read_frame(index=None):
    """Grab one video frame from the webcam without writing anything to disk."""
    cam = _ensure_capture(index=index)
    with _lock:
        ok, frame = cam.read()
        if not ok or frame is None:
            time.sleep(0.1)
            ok, frame = cam.read()
    if not ok or frame is None:
        raise RuntimeError("Camera capture failed: no frame was returned.")
    return frame


def Camera_start(index=None):
    """Open the webcam now and keep it ready. Returns True when ready.

    Also cleans up expired auto-saved photos left in Code/captures/.
    """
    _cleanup_captures()
    _ensure_capture(index=index)
    return True


def Camera_capture_jpeg_bytes(index=None):
    """Capture one photo in memory and return JPEG bytes (no file is written)."""
    frame = _read_frame(index=index)
    cv2 = _load_cv2()
    quality = int(getattr(cv2, "IMWRITE_JPEG_QUALITY", 90))
    ok, buffer = cv2.imencode(".jpg", frame, [quality, 90])
    if not ok or buffer is None:
        raise RuntimeError("Could not encode captured frame as JPEG.")
    return buffer.tobytes()


def Camera_capture_base64(index=None):
    """Capture one photo in memory and return its base64 JPEG string (no file)."""
    return base64.b64encode(Camera_capture_jpeg_bytes(index=index)).decode("ascii")


def Camera_capture(output_path=None, index=None):
    """Capture one photo from the webcam and save it to a file.

    Args:
        output_path: Optional file path (.jpg/.png). Defaults to a timestamped
                     `capture-*` file in Code/captures/ (auto-deleted after
                     NOVA_CAPTURE_MAX_AGE or once beyond NOVA_CAPTURE_KEEP).
        index: Optional camera device index (defaults to NOVA_CAMERA_INDEX).

    Returns:
        Path to the saved image file.
    """
    frame = _read_frame(index=index)
    cv2 = _load_cv2()
    output = Path(output_path) if output_path else _default_capture_path(".jpg")
    if output.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        output = output.with_suffix(".jpg")
    output.parent.mkdir(parents=True, exist_ok=True)

    if not cv2.imwrite(str(output), frame):
        raise RuntimeError(f"Could not save camera image to: {output}")
    _cleanup_captures()
    return output


def Camera_save_data(data, output_path=None):
    """Save a base64 JPEG/PNG image (for example from a browser snapshot).

    Args:
        data: Base64 string or data URL.
        output_path: Optional destination path (defaults to Code/captures/).

    Returns:
        Path to the saved image file.
    """
    raw = decode_base64_image(data)
    extension = image_extension(raw)
    output = Path(output_path) if output_path else _default_capture_path(extension)
    if output.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        output = output.with_suffix(extension)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(raw)
    _cleanup_captures()
    return output


def Camera_stop():
    """Release the webcam so other apps can use it."""
    global _camera, _camera_index
    with _lock:
        if _camera is not None:
            try:
                _camera.release()
            except Exception:
                pass
        _camera = None
        _camera_index = None
    return True


def Camera_cleanup():
    """Immediately delete expired/excess auto-saved `capture-*` files."""
    _cleanup_captures()
    global _last_cleanup
    _last_cleanup = time.monotonic()
    return True


def Camera_status():
    """Return a small dictionary describing the camera state.

    Also runs the periodic auto-delete sweep (at most once per minute) so
    saved `capture-*` photos expire even while Nova sits idle.
    """
    global _last_cleanup
    now = time.monotonic()
    if now - _last_cleanup >= 60:
        _last_cleanup = now
        _cleanup_captures()
    with _lock:
        opened = _camera is not None and _camera.isOpened()
        index = _camera_index
    return {
        "opencv_installed": _opencv_installed(),
        "opened": opened,
        "available": opened,
        "index": config.CAMERA_INDEX if index is None else index,
    }


# Lowercase aliases for people who prefer Python snake_case names.
camera_start = Camera_start
camera_capture_jpeg_bytes = Camera_capture_jpeg_bytes
camera_capture_base64 = Camera_capture_base64
camera_capture = Camera_capture
camera_cleanup = Camera_cleanup
camera_save_data = Camera_save_data
camera_stop = Camera_stop
camera_status = Camera_status

# Make sure an open webcam handle is released when Nova exits.
atexit.register(Camera_stop)
