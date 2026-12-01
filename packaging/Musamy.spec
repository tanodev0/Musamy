# PyInstaller: genera dist/Musamy.app  (usar packaging/build_app.sh)
import os

ROOT = os.path.dirname(SPECPATH)  # noqa: F821  (SPECPATH lo define PyInstaller)

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "piano_roll.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "soundfonts"), "soundfonts"),
           (os.path.join(ROOT, "muscriptor_worker.py"), ".")],
    hiddenimports=["mido.backends.rtmidi", "rtmidi", "yt_dlp"],
    excludes=["tkinter", "numpy"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Musamy",
    console=False,
    argv_emulation=True,          # abrir un .mid con «Abrir con > Musamy»
)
coll = COLLECT(exe, a.binaries, a.datas, name="Musamy")  # noqa: F821
app = BUNDLE(  # noqa: F821
    coll,
    name="Musamy.app",
    icon=os.path.join(ROOT, "build", "Musamy.icns"),
    bundle_identifier="local.musamy",
    info_plist={
        "CFBundleName": "Musamy",
        "CFBundleDisplayName": "Musamy",
        "CFBundleShortVersionString": "1.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
        "CFBundleDocumentTypes": [{
            "CFBundleTypeName": "Archivo MIDI",
            "CFBundleTypeRole": "Editor",
            "LSHandlerRank": "Alternate",
            "LSItemContentTypes": ["public.midi-audio"],
            "CFBundleTypeExtensions": ["mid", "midi"],
        }, {
            "CFBundleTypeName": "Audio (se convierte a MIDI)",
            "CFBundleTypeRole": "Viewer",
            "LSHandlerRank": "Alternate",
            "LSItemContentTypes": ["public.audio"],
        }],
    },
)
