"""Nova plug-in modules.

Modules are declared explicitly in `Code/main.py` (for example `camera_module`
and `blurt_module`) and started/stopped individually. There is no automatic
folder discovery, so main.py always shows exactly which modules run.
"""

from .base import NovaModule

# Modules started in this process, stored as {module_name: module_instance}.
_registry = {}


def start_module(module, app):
    """Set up and start one explicitly declared module instance.

    `module` is the object imported from a module file (its `MODULE` variable,
    for example `camera.MODULE`). Returns the module's status dictionary.
    """
    if module is None:
        return None
    if not isinstance(module, NovaModule):
        raise TypeError("module must be a NovaModule instance")
    _registry[module.name] = module
    if not getattr(module, "enabled", True):
        return module.status()
    try:
        module.setup(app)
        module.start()
    except Exception as exc:
        # One broken module should not stop Nova or the other modules.
        print(f"Warning: module {module.name} failed to start: {exc}")
    return module.status()


def stop_module(module):
    """Stop one explicitly declared module instance."""
    if module is None:
        return False
    if getattr(module, "started", False):
        try:
            module.stop()
        except Exception as exc:
            print(f"Warning: module {module.name} failed to stop: {exc}")
        finally:
            module.started = False
    return True


def get_module(name):
    """Return one declared module by name, or None."""
    return _registry.get(name)


def list_modules():
    """Return status dictionaries for all declared modules."""
    return [module.status() for module in _registry.values()]


def enabled_modules():
    """Return declared modules that are enabled."""
    return [
        module
        for module in _registry.values()
        if getattr(module, "enabled", True)
    ]
