"""Camera module: captures webcam photos using the shared camera helpers.

Plug-in module discovered automatically by `nova.modules`. Capture logic lives
in `Code/nova/camera.py` so both Python callers and the web server can use it.
"""

from .. import camera
from .base import NovaModule


class CameraModule(NovaModule):
    name = "camera"
    description = "Captures webcam photos with OpenCV."
    version = "1.0.0"
    enabled = True

    def __init__(self):
        super().__init__()
        self.last_error = None

    def setup(self, app):
        self.app = app

    def start(self):
        # Open the camera if possible. A missing camera or missing OpenCV should
        # not stop Nova from starting; captures will report the error later.
        self.last_error = None
        try:
            camera.Camera_start()
            self.started = True
        except Exception as exc:
            self.last_error = str(exc)
            self.started = False
            print(f"Warning: camera unavailable ({exc})")

    def capture(self, output_path=None):
        """Capture one photo and return its file path."""
        path = camera.Camera_capture(output_path=output_path)
        self.started = True
        self.last_error = None
        return path

    def capture_frame(self, output_path):
        """Save one image to output_path (template-compatible name)."""
        return self.capture(output_path)

    def capture_base64(self):
        """Capture one photo in RAM as base64 (no file written to disk)."""
        b64 = camera.Camera_capture_base64()
        self.started = True
        self.last_error = None
        return b64

    def stop(self):
        camera.Camera_stop()
        self.started = False

    def status(self):
        status = super().status()
        status["available"] = self.started and camera.Camera_status()["available"]
        if self.last_error:
            status["error"] = self.last_error
        return status


MODULE = CameraModule()
