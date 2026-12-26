"""
Instalador oficial Windows para o Navegador Stealth.
Baixa a versão mais recente diretamente dos Releases do GitHub, instala na pasta
de aplicativos do usuário (%LOCALAPPDATA%\\Programs\\NavegadorStealth), cria
atalhos no Menu Iniciar / Área de Trabalho e registra o desinstalador no Windows.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
import zipfile
from pathlib import Path

import requests

if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from navegador_app import build_app_pixmap, ensure_ico_file, get_dark_stylesheet
from navegador_core import APP_NAME, GITHUB_REPO

ASSET_ZIP_NAME = "NavegadorStealth-win64.zip"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\NavegadorStealth"


def default_install_dir() -> Path:
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    return local_app / "Programs" / "NavegadorStealth"


def _create_shortcut(lnk_path: Path, target: Path, args: str, workdir: Path, icon: Path, desc: str) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{str(lnk_path).replace(chr(39), chr(39)*2)}'); "
        f"$Shortcut.TargetPath = '{str(target).replace(chr(39), chr(39)*2)}'; "
        f"$Shortcut.Arguments = '{args.replace(chr(39), chr(39)*2)}'; "
        f"$Shortcut.WorkingDirectory = '{str(workdir).replace(chr(39), chr(39)*2)}'; "
        f"$Shortcut.IconLocation = '{str(icon).replace(chr(39), chr(39)*2)}'; "
        f"$Shortcut.Description = '{desc.replace(chr(39), chr(39)*2)}'; "
        "$Shortcut.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def _register_windows_uninstall(install_dir: Path, version: str, exe_path: Path) -> None:
    total_kb = sum(p.stat().st_size for p in install_dir.rglob("*") if p.is_file()) // 1024
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "flintphp")
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(exe_path))
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{exe_path}" --uninstall')
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, max(1, int(total_kb)))


def perform_install(
    install_dir: Path,
    create_desktop: bool,
    create_start_menu: bool,
    progress_cb=None,
) -> tuple[bool, str, str]:
    """Executa download do GitHub Release, extração e registro no Windows."""
    def _emit(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    tmp_zip = Path(tempfile.gettempdir()) / f"navegador_stealth_setup_{os.getpid()}.zip"
    staging_dir = install_dir.parent / f".staging_NavegadorStealth_{os.getpid()}"

    try:
        _emit(2, f"Consultando versão mais recente em github.com/{GITHUB_REPO}...")
        resp = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json"},
            timeout=15,
        )
        resp.raise_for_status()
        release = resp.json()
        version = (release.get("tag_name") or "1.0.0").lstrip("v")

        asset = next(
            (a for a in release.get("assets", []) if a.get("name") == ASSET_ZIP_NAME),
            None,
        )
        if not asset:
            return False, f"Arquivo '{ASSET_ZIP_NAME}' não encontrado no release v{version}.", ""

        url = asset["browser_download_url"]
        total_bytes = int(asset.get("size") or 0)
        downloaded = 0
        start_ts = time.monotonic()
        last_emit = 0.0

        with requests.get(url, stream=True, timeout=(15, 60)) as dl:
            dl.raise_for_status()
            total_bytes = int(dl.headers.get("content-length") or total_bytes)
            with open(tmp_zip, "wb") as fh:
                for chunk in dl.iter_content(chunk_size=262144):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    downloaded += len(chunk)
                    now = time.monotonic()
                    if now - last_emit >= 0.12:
                        elapsed = max(0.1, now - start_ts)
                        speed = (downloaded / (1024 * 1024)) / elapsed
                        if total_bytes > 0:
                            pct = 5 + int((downloaded / total_bytes) * 65)
                            _emit(
                                min(70, pct),
                                f"Baixando v{version}: {downloaded / 1048576:.1f} / "
                                f"{total_bytes / 1048576:.1f} MB ({speed:.1f} MB/s)",
                            )
                        else:
                            _emit(35, f"Baixando v{version}: {downloaded / 1048576:.1f} MB")
                        last_emit = now

        _emit(72, "Fechando instâncias anteriores (se houver)...")
        subprocess.run(
            ["taskkill", "/F", "/IM", "NavegadorStealth.exe"],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )
        time.sleep(0.4)

        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        staging_dir.mkdir(parents=True, exist_ok=True)

        _emit(75, "Extraindo arquivos do aplicativo...")
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            members = zf.infolist()
            total_m = max(1, len(members))
            for idx, m in enumerate(members, start=1):
                zf.extract(m, staging_dir)
                if idx % 30 == 0 or idx == total_m:
                    pct = 75 + int((idx / total_m) * 18)
                    _emit(min(93, pct), f"Extraindo ({idx}/{total_m})...")

        _emit(94, f"Instalando em {install_dir}...")
        if install_dir.exists():
            shutil.rmtree(install_dir)
        install_dir.parent.mkdir(parents=True, exist_ok=True)
        staging_dir.rename(install_dir)

        (install_dir / "version.json").write_text(
            json.dumps({"version": version, "repo": GITHUB_REPO}, indent=2),
            encoding="utf-8",
        )

        exe_path = install_dir / "NavegadorStealth.exe"
        ico_path = install_dir / "navegador_stealth.ico"
        if not ico_path.exists():
            ensure_ico_file(ico_path)
        icon_for_lnk = ico_path if ico_path.exists() else exe_path

        _emit(96, "Criando atalhos e registro no Windows...")
        if create_desktop:
            desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
            _create_shortcut(
                desktop / "Navegador Stealth.lnk",
                exe_path,
                "",
                install_dir,
                icon_for_lnk,
                "Navegador Anti-Rastreamento (Camoufox)",
            )

        if create_start_menu:
            start_menu = (
                Path(os.environ.get("APPDATA", ""))
                / "Microsoft"
                / "Windows"
                / "Start Menu"
                / "Programs"
                / "Navegador Stealth"
            )
            _create_shortcut(
                start_menu / "Navegador Stealth.lnk",
                exe_path,
                "",
                install_dir,
                icon_for_lnk,
                "Navegador Anti-Rastreamento (Camoufox)",
            )
            _create_shortcut(
                start_menu / "Desinstalar Navegador Stealth.lnk",
                exe_path,
                "--uninstall",
                install_dir,
                icon_for_lnk,
                "Desinstalar Navegador Stealth",
            )

        _register_windows_uninstall(install_dir, version, exe_path)
        _emit(100, f"Instalação concluída (v{version})!")
        return True, f"{APP_NAME} v{version} instalado com sucesso!", str(exe_path)
    except Exception as exc:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        return False, f"Erro durante a instalação:\n{exc}", ""
    finally:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass


class InstallWorkerThread(QThread):
    progress = Signal(int, str)
    finished_install = Signal(bool, str, str)

    def __init__(self, install_dir: Path, desktop: bool, start_menu: bool) -> None:
        super().__init__()
        self.install_dir = install_dir
        self.desktop = desktop
        self.start_menu = start_menu

    def run(self) -> None:
        ok, msg, exe_path = perform_install(
            self.install_dir,
            self.desktop,
            self.start_menu,
            progress_cb=lambda pct, text: self.progress.emit(pct, text),
        )
        self.finished_install.emit(ok, msg, exe_path)


class InstallerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Instalador — {APP_NAME}")
        self.setMinimumSize(580, 470)
        self.resize(600, 490)
        self.setWindowIcon(QIcon(build_app_pixmap(128)))
        self.worker: InstallWorkerThread | None = None
        self.installed_exe = ""

        root = QWidget()
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(14)

        # Cabeçalho
        header = QFrame()
        header.setProperty("class", "Card")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 14, 16, 14)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(build_app_pixmap(52))
        icon_lbl.setFixedSize(52, 52)

        t_col = QVBoxLayout()
        lbl_t = QLabel(f"Instalar {APP_NAME}")
        lbl_t.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        lbl_t.setStyleSheet("color: #ffffff;")
        lbl_s = QLabel(f"Baixa a versão oficial do GitHub ({GITHUB_REPO}) e instala no Windows")
        lbl_s.setProperty("class", "Muted")
        t_col.addWidget(lbl_t)
        t_col.addWidget(lbl_s)

        h_layout.addWidget(icon_lbl)
        h_layout.addSpacing(10)
        h_layout.addLayout(t_col, stretch=1)
        layout.addWidget(header)

        # Opções
        opts = QFrame()
        opts.setProperty("class", "Card")
        o_layout = QVBoxLayout(opts)
        o_layout.setContentsMargins(16, 14, 16, 14)
        o_layout.setSpacing(10)

        lbl_dir = QLabel("Pasta de instalação:")
        lbl_dir.setProperty("class", "SectionTitle")
        o_layout.addWidget(lbl_dir)

        dir_row = QHBoxLayout()
        self.txt_dir = QLineEdit(str(default_install_dir()))
        self.btn_browse = QPushButton("Procurar...")
        self.btn_browse.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.txt_dir, stretch=1)
        dir_row.addWidget(self.btn_browse)
        o_layout.addLayout(dir_row)

        self.chk_desktop = QCheckBox("Criar atalho na Área de Trabalho")
        self.chk_desktop.setChecked(True)
        self.chk_start = QCheckBox("Criar atalho no Menu Iniciar")
        self.chk_start.setChecked(True)
        self.chk_launch = QCheckBox("Abrir o Navegador Stealth ao concluir")
        self.chk_launch.setChecked(True)

        o_layout.addWidget(self.chk_desktop)
        o_layout.addWidget(self.chk_start)
        o_layout.addWidget(self.chk_launch)
        layout.addWidget(opts)

        # Progresso
        prog_card = QFrame()
        prog_card.setProperty("class", "Card")
        p_layout = QVBoxLayout(prog_card)
        p_layout.setContentsMargins(16, 12, 16, 12)
        p_layout.setSpacing(8)

        self.lbl_status = QLabel("Pronto para instalar.")
        self.lbl_status.setStyleSheet("color: #c9d1d9;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        p_layout.addWidget(self.lbl_status)
        p_layout.addWidget(self.progress_bar)
        layout.addWidget(prog_card)

        # Botões
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.clicked.connect(self.close)
        self.btn_install = QPushButton("Instalar")
        self.btn_install.setObjectName("LaunchBtn")
        self.btn_install.setMinimumWidth(150)
        self.btn_install.clicked.connect(self._start_install)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_install)
        layout.addLayout(btn_row)

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Escolha a pasta de instalação", self.txt_dir.text())
        if chosen:
            path = Path(chosen)
            if path.name.lower() != "navegadorstealth":
                path = path / "NavegadorStealth"
            self.txt_dir.setText(str(path))

    def _start_install(self) -> None:
        install_dir = Path(self.txt_dir.text().strip())
        if not str(install_dir):
            QMessageBox.warning(self, "Pasta inválida", "Informe uma pasta de instalação válida.")
            return

        self.btn_install.setEnabled(False)
        self.btn_browse.setEnabled(False)
        self.txt_dir.setEnabled(False)
        self.btn_cancel.setEnabled(False)

        self.worker = InstallWorkerThread(
            install_dir,
            self.chk_desktop.isChecked(),
            self.chk_start.isChecked(),
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_install.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(pct)
        self.lbl_status.setText(msg)

    def _on_finished(self, ok: bool, msg: str, exe_path: str) -> None:
        if not ok:
            self.lbl_status.setStyleSheet("color: #f85149;")
            self.lbl_status.setText("Falha na instalação.")
            self.btn_install.setEnabled(True)
            self.btn_browse.setEnabled(True)
            self.txt_dir.setEnabled(True)
            self.btn_cancel.setEnabled(True)
            QMessageBox.critical(self, "Erro na Instalação", msg)
            return

        self.installed_exe = exe_path
        self.lbl_status.setStyleSheet("color: #3fb950; font-weight: 600;")
        self.lbl_status.setText(msg)
        QMessageBox.information(self, "Instalação Concluída", msg)

        if self.chk_launch.isChecked() and exe_path and Path(exe_path).exists():
            subprocess.Popen([exe_path], cwd=str(Path(exe_path).parent))
        self.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Instalador {APP_NAME}")
    parser.add_argument("--silent", action="store_true", help="Instala silenciosamente na pasta padrão")
    args = parser.parse_args(argv)

    if args.silent:
        ok, msg, _ = perform_install(default_install_dir(), create_desktop=False, create_start_menu=True)
        print(msg)
        return 0 if ok else 1

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(get_dark_stylesheet())
    win = InstallerWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
