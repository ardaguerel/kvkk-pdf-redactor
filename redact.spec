# PyInstaller recipe: one file, no console window.  pyinstaller redact.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["redact.py"],
    datas=[("tessdata", "tessdata"), ("assets", "assets"), ("models", "models"), ("LICENSE", ".")] + collect_data_files("sv_ttk"),
    hiddenimports=["redactor.window"],
    excludes=["pytest", "matplotlib", "IPython", "pandas", "scipy"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, a.binaries, a.datas,
    name="KVKK-PDF-Redactor",
    icon="assets/icon.ico",
    version="assets/version.txt",
    console=False,
    upx=False,
)
