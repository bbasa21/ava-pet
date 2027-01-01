"""Early-startup diagnostics for AVA PET Android crash investigation."""
import os
import sys
import threading
import traceback
from datetime import datetime


_LOG_PATH = None


def _resolve_log_path():
    global _LOG_PATH
    if _LOG_PATH:
        return _LOG_PATH

    # Prefer the app-specific external files directory on Android 10+.
    try:
        from jnius import autoclass
        Activity = autoclass("org.kivy.android.PythonActivity")
        activity = Activity.mActivity
        directory = activity.getExternalFilesDir(None)
        if directory is not None:
            _LOG_PATH = os.path.join(
                str(directory.getAbsolutePath()),
                "AVA-PET-startup.log",
            )
            return _LOG_PATH
    except Exception:
        pass

    # Fallback to the app's private writable directory.
    base = (
        os.environ.get("ANDROID_PRIVATE")
        or os.environ.get("HOME")
        or os.path.dirname(os.path.abspath(__file__))
    )
    _LOG_PATH = os.path.join(base, "AVA-PET-startup.log")
    return _LOG_PATH


def log(message):
    line = f"{datetime.now().isoformat(timespec='seconds')} | {message}"
    try:
        path = _resolve_log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(line + "\n")
            stream.flush()
    except Exception:
        pass

    # Android logcat is a second independent diagnostic channel.
    try:
        from jnius import autoclass
        autoclass("android.util.Log").i("AVA_STARTUP", str(message))
    except Exception:
        pass


def log_exception(where, exc_type=None, exc_value=None, exc_tb=None):
    if exc_type is None:
        exc_type, exc_value, exc_tb = sys.exc_info()
    details = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    log(f"UNHANDLED EXCEPTION at {where}\n{details}")


def _main_exception_hook(exc_type, exc_value, exc_tb):
    log_exception("sys.excepthook", exc_type, exc_value, exc_tb)
    try:
        sys.__excepthook__(exc_type, exc_value, exc_tb)
    except Exception:
        pass


def _thread_exception_hook(args):
    log_exception(
        f"thread:{getattr(args.thread, 'name', 'unknown')}",
        args.exc_type,
        args.exc_value,
        args.exc_traceback,
    )


sys.excepthook = _main_exception_hook
if hasattr(threading, "excepthook"):
    threading.excepthook = _thread_exception_hook

log("DIAGNOSTIC HANDLER INSTALLED; Python process starting.")
