"""
Script de build para Windows:
1. Compila o aplicativo principal (NavegadorStealth.exe + _internal/)
2. Gera o pacote NavegadorStealth-win64.zip para o GitHub Releases
3. Compila o instalador standalone NavegadorStealth_Setup.exe (--onefile)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from navegador_app import ensure_ico_file  # noqa: E402

SRC_DIR = Path(__file__).resolve().parent
APP_ROOT = SRC_DIR.parent
BUILD_DIR = APP_ROOT / "_build_tmp"
DIST_DIR = BUILD_DIR / "dist"
WORK_DIR = BUILD_DIR / "work"
RELEASE_DIR = APP_ROOT / "release"
ICO_FILE = APP_ROOT / "navegador_stealth.ico"


def _zip_directory(src_dir: Path, out_zip: Path) -> None:
    if out_zip.exists():
        out_zip.unlink()
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in src_dir.rglob("*"):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(src_dir))


def build() -> None:
    app = QApplication.instance() or QApplication([])
    ensure_ico_file(ICO_FILE)
    del app

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build principal (--onedir)
    app_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "NavegadorStealth",
        "--icon",
        str(ICO_FILE),
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(WORK_DIR),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(SRC_DIR),
        "--collect-all",
        "camoufox",
        "--collect-all",
        "fpgen",
        "--collect-all",
        "playwright",
        "--collect-all",
        "language_tags",
        "--collect-all",
        "ua_parser",
        "--copy-metadata",
        "playwright",
        "--copy-metadata",
        "camoufox",
        "--copy-metadata",
        "fpgen",
        str(SRC_DIR / "navegador_app.py"),
    ]
    print("Compilando NavegadorStealth.exe...")
    subprocess.run(app_cmd, check=True, cwd=str(APP_ROOT))

    compiled_dir = DIST_DIR / "NavegadorStealth"
    shutil.copy2(ICO_FILE, compiled_dir / "navegador_stealth.ico")

    # 2. Empacota zip para GitHub Releases e atualiza cópia local
    zip_out = RELEASE_DIR / "NavegadorStealth-win64.zip"
    print(f"Gerando pacote {zip_out.name}...")
    _zip_directory(compiled_dir, zip_out)

    target_exe = APP_ROOT / "NavegadorStealth.exe"
    target_internal = APP_ROOT / "_internal"
    if target_exe.exists():
        target_exe.unlink()
    if target_internal.exists():
        shutil.rmtree(target_internal)
    shutil.move(str(compiled_dir / "NavegadorStealth.exe"), str(target_exe))
    shutil.move(str(compiled_dir / "_internal"), str(target_internal))

    # 3. Build do Instalador (--onefile leve, sem Playwright/NumPy)
    setup_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "NavegadorStealth_Setup",
        "--icon",
        str(ICO_FILE),
        "--distpath",
        str(RELEASE_DIR),
        "--workpath",
        str(WORK_DIR / "setup"),
        "--specpath",
        str(BUILD_DIR),
        "--paths",
        str(SRC_DIR),
        "--exclude-module",
        "playwright",
        "--exclude-module",
        "camoufox",
        "--exclude-module",
        "fpgen",
        "--exclude-module",
        "numpy",
        str(SRC_DIR / "installer_app.py"),
    ]
    print("Compilando NavegadorStealth_Setup.exe...")
    subprocess.run(setup_cmd, check=True, cwd=str(APP_ROOT))

    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    print(f"Builds concluídos em {RELEASE_DIR}")


if __name__ == "__main__":
    build()
