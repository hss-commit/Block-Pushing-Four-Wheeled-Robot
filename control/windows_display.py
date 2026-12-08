"""Set Windows rendering scale before creating any application windows."""
import sys


def enable_system_dpi_awareness():
    if sys.platform != 'win32':
        return
    from ctypes import windll, wintypes

    setting = windll.user32.SetProcessDpiAwarenessContext
    setting.argtypes = [wintypes.HANDLE]
    # Tk 8.6 lays out at its initial DPI. Use that scale without bitmap stretching.
    # An existing manifest or host can already own the process DPI setting.
    setting(-2)  # DPI_AWARENESS_CONTEXT_SYSTEM_AWARE
