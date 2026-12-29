"""Base class for Nova add-on modules.

New modules live in `Code/nova/modules/` and are declared explicitly in
`main.py` (`Module_start` / `Module_stop`). Think of them like Modulino modules:
each one is small, focused, and plugs into the same lifecycle (`setup`,
`start`, `stop`).
"""


class NovaModule:
    # Class attributes are defaults shared by every module that does not
    # override them in its own subclass.
    name = "unnamed_module"
    description = ""
    version = "0.1.0"
    enabled = True  # set to False in a module to keep it from starting

    def __init__(self):
        # `self` is this particular module object. Values set on self belong
        # only to this module instance.
        self.app = None  # will be set to the Nova backend in setup()
        self.started = False  # True while start() has run and stop() has not

    def setup(self, app):
        """Called once at startup.

        `app` is the Nova backend module, so a module can call functions like
        `app.get_reply(...)` or `app.stream_chat_response(...)`.
        """
        self.app = app

    def start(self):
        """Called after setup. Start threads or open hardware here."""
        self.started = True

    def stop(self):
        """Called on shutdown. Stop threads and release hardware here."""
        self.started = False

    def status(self):
        """Return a plain dictionary describing this module's current state."""
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "enabled": self.enabled,
            "started": self.started,
        }
