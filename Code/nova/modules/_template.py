"""Template for a new Nova module.

Copy this file to a new name, for example `my_module.py`, then set
`enabled = True` and declare it in `Code/main.py` with
`server.Module_start(my_module)`.

Modules are started only when declared individually in `main.py`.
"""

from .base import NovaModule


class MyModule(NovaModule):
    name = "my_module"
    description = "Describe what this module does."
    version = "0.1.0"
    enabled = False  # change to True when ready

    def setup(self, app):
        # `app` is the Nova backend. Useful functions:
        #   app.get_reply("hello")              -> full reply text
        #   app.stream_chat_response("hello")   -> streamed events
        self.app = app
        print(f"[{self.name}] ready")

    def start(self):
        # Start background threads or open hardware here.
        # Example:
        # import threading
        # self.thread = threading.Thread(target=self.run_loop, daemon=True)
        # self.thread.start()
        self.started = True

    def stop(self):
        # Stop threads and release hardware here.
        self.started = False


# The loader looks for a variable named MODULE in every module file. This one
# line is what actually plugs the class above into Nova.
MODULE = MyModule()
