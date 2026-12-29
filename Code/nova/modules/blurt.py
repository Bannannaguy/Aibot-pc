"""Blurt module: lets Nova blurt out spontaneous remarks every few minutes.

Runs on `nova.blurt` in a background thread. Blurts appear in the web chat
automatically (and are spoken by the page when VOICE is on). Use the header
BLURT toggle button or `NOVA_BLURT_*` environment variables to control it.
"""

from .. import blurt
from .base import NovaModule


class BlurtModule(NovaModule):
    name = "blurt"
    description = "Blurts out random spontaneous remarks every few minutes."
    version = "1.0.0"
    enabled = True

    def setup(self, app):
        self.app = app

    def start(self):
        blurt.Blurt_start()
        self.started = True

    def stop(self):
        blurt.Blurt_stop()
        self.started = False

    def blurt_now(self):
        """Trigger an immediate blurt on the background thread."""
        return blurt.Blurt_trigger_now()

    def status(self):
        status = super().status()
        status.update(blurt.Blurt_status())
        return status


MODULE = BlurtModule()
