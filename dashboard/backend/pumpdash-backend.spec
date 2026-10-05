# PyInstaller build for the backend sidecar, shared by CI, build.bat and
# `npm run build:sidecar`:
#   pyinstaller --noconfirm pumpdash-backend.spec
#
# No hidden imports are listed: the app's own modules are imported statically,
# and the uvicorn and keyring hooks that ship with PyInstaller collect the
# protocol and keychain backends those two load at runtime.

a = Analysis(['server.py'])
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='pumpdash-backend',
    # console subsystem keeps stdout/stderr valid; Tauri starts the sidecar
    # without a window, so nothing is shown
    console=True,
    # UPX-packed executables are a common antivirus false positive
    upx=False,
)
