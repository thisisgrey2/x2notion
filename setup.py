import os
import platform
import sys

from setuptools import setup


def disable_py2app_codesign():
    if os.environ.get("PY2APP_DISABLE_CODESIGN", "1") != "1":
        return
    try:
        import py2app.build_app as build_app
        import py2app.util as util
    except Exception:
        return

    def _noop_codesign(_bundle):
        return

    util.codesign_adhoc = _noop_codesign
    build_app.codesign_adhoc = _noop_codesign


def ensure_tk_available():
    try:
        import _tkinter  # noqa: F401
    except ModuleNotFoundError as exc:
        raise SystemExit(
            "\nThis Python interpreter does not include Tk support (_tkinter).\n"
            "Build the app with a python.org Framework Python that includes Tk:\n"
            "  /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 -m venv .venv-macos\n"
            "  source .venv-macos/bin/activate\n"
            "  pip install -r requirements.txt\n"
            "  python setup.py py2app\n"
        ) from exc


def ensure_supported_tk_version():
    try:
        import tkinter
    except Exception:
        return

    tk_version = float(getattr(tkinter, "TkVersion", 0.0))
    if tk_version >= 9.0:
        raise SystemExit(
            "\nUnsupported Tk version for this py2app build path.\n"
            f"Detected Tk {tkinter.TkVersion}. Tk 9 builds can crash immediately on launch.\n"
            "Use a python.org Framework Python that bundles Tk 8.6, then rebuild.\n"
        )


def ensure_supported_macos_python():
    # Xcode/system Python on recent macOS can crash Tk apps at launch
    # (abort in RegisterApplication). Require a python.org Framework build.
    if platform.system() != "Darwin":
        return

    exe = os.path.realpath(sys.executable)
    if "Xcode.app/Contents/Developer/Library/Frameworks/Python3.framework" in exe:
        raise SystemExit(
            "\nUnsupported Python interpreter for Tk app packaging.\n"
            "Detected Xcode/system Python, which can crash at launch.\n"
            "Use python.org Framework Python instead, for example:\n"
            "  /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 -m venv .venv-macos\n"
            "  source .venv-macos/bin/activate\n"
            "  pip install -r requirements.txt\n"
            "  python setup.py py2app\n"
        )


ensure_supported_macos_python()
ensure_tk_available()
ensure_supported_tk_version()
disable_py2app_codesign()

APP = ["app.py"]
DATA_FILES = [("", ["config.json"])]
OPTIONS = {
    "alias": True,
    "argv_emulation": False,
    "packages": ["requests"],
    "plist": {
        "CFBundleName": "x2notion",
        "CFBundleDisplayName": "x2notion",
        "CFBundleIdentifier": "com.local.xtonotionimporter",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleVersion": "1.0.0",
        "NSHighResolutionCapable": True,
    },
}

setup(
    app=APP,
    name="x2notion",
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
