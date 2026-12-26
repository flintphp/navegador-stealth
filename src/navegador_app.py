"""
Aplicativo Windows (PySide6) para abrir instâncias não rastreáveis do Camoufox,
com layout responsivo, atualização rápida em segundo plano e desinstalador integrado.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
import winreg
from dataclasses import dataclass
from pathlib import Path

if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from navegador_core import (
    APP_NAME,
    APP_VERSION,
    BASE_DIR,
    DATA_DIR,
    INSTALL_DIR,
    LOGS_DIR,
    QUICK_URLS,
    AppUpdateResult,
    BrowserLaunchConfig,
    UpdateCheckResult,
    check_app_update_fast,
    check_camoufox_update_fast,
    clear_profile_data,
    create_profile,
    delete_profile,
    ensure_directories,
    get_installed_camoufox_info,
    install_camoufox_release,
    list_profiles,
    load_saved_config,
    normalize_url,
    parse_proxy_string,
    run_browser_session,
    save_config,
)

ICON_PATH = BASE_DIR / "navegador_stealth.ico"
UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\NavegadorStealth"


def _ensure_ui_icons() -> tuple[str, str]:
    """Gera ícones PNG nítidos (check e seta) para os estilos Qt QSS."""
    ui_dir = Path(tempfile.gettempdir()) / "navegador_stealth_ui"
    ui_dir.mkdir(parents=True, exist_ok=True)
    check_path = ui_dir / "check_white.png"
    arrow_path = ui_dir / "chevron_down.png"

    if not check_path.exists():
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(3, 8, 6, 12)
        p.drawLine(6, 12, 13, 4)
        p.end()
        pm.save(str(check_path), "PNG")

    if not arrow_path.exists():
        pm = QPixmap(12, 12)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#8b949e"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(2, 4, 6, 8)
        p.drawLine(6, 8, 10, 4)
        p.end()
        pm.save(str(arrow_path), "PNG")

    return check_path.as_posix(), arrow_path.as_posix()


def get_dark_stylesheet() -> str:
    """Retorna o stylesheet completo com indicadores customizados nítidos."""
    check_url, arrow_url = _ensure_ui_icons()
    return f"""
QMainWindow, QWidget#RootWidget, QWidget#ScrollContent {{
    background-color: #0d1117;
    color: #e6edf3;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}}
QScrollArea#MainScroll {{
    background-color: #0d1117;
    border: none;
}}
QScrollBar:vertical {{
    background: #0d1117;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #30363d;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #484f58;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QFrame.Card {{
    background-color: #161b22;
    border: 1px solid #30363d;
    border-radius: 12px;
}}
QLabel.SectionTitle {{
    color: #f0f6fc;
    font-size: 13.5px;
    font-weight: 600;
}}
QLabel.Muted {{
    color: #8b949e;
    font-size: 12px;
}}
QLineEdit {{
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 7px 11px;
    min-height: 20px;
    color: #e6edf3;
    selection-background-color: #f97316;
}}
QLineEdit:focus {{
    border: 1px solid #f97316;
}}
QLineEdit:disabled {{
    color: #6e7681;
    background-color: #12161c;
    border-color: #21262d;
}}
QComboBox {{
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 6px 30px 6px 11px;
    min-height: 22px;
    color: #e6edf3;
}}
QComboBox:focus {{
    border: 1px solid #f97316;
}}
QComboBox:disabled {{
    color: #6e7681;
    background-color: #12161c;
    border-color: #21262d;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 26px;
    border-left: 1px solid #21262d;
}}
QComboBox::down-arrow {{
    image: url("{arrow_url}");
    width: 12px;
    height: 12px;
}}
QComboBox QAbstractItemView {{
    background-color: #161b22;
    color: #e6edf3;
    border: 1px solid #30363d;
    selection-background-color: #f97316;
    outline: 0;
}}
QPushButton {{
    background-color: #21262d;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 7px 14px;
    min-height: 20px;
    color: #e6edf3;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: #30363d;
    border-color: #8b949e;
}}
QPushButton:pressed {{
    background-color: #161b22;
}}
QPushButton:disabled {{
    color: #6e7681;
    background-color: #161b22;
    border-color: #21262d;
}}
QPushButton#LaunchBtn {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #ea580c, stop:1 #f97316);
    border: none;
    border-radius: 10px;
    color: #ffffff;
    font-size: 14.5px;
    font-weight: 700;
    padding: 12px 22px;
    min-height: 22px;
}}
QPushButton#LaunchBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #f97316, stop:1 #fb923c);
}}
QPushButton#LaunchBtn:pressed {{
    background-color: #c2410c;
}}
QPushButton#LaunchBtn:disabled {{
    background: #30363d;
    color: #8b949e;
}}
QPushButton#UpdateNowBtn {{
    background-color: #1f6feb;
    border: 1px solid #388bfd;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#UpdateNowBtn:hover {{
    background-color: #388bfd;
}}
QPushButton.ChipBtn {{
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 13px;
    padding: 4px 12px;
    min-height: 16px;
    font-size: 11.5px;
    color: #c9d1d9;
}}
QPushButton.ChipBtn:hover {{
    border-color: #f97316;
    color: #ffffff;
}}
QPushButton.DangerBtn {{
    color: #f85149;
    border-color: #492326;
    background-color: #1c1214;
}}
QPushButton.DangerBtn:hover {{
    background-color: #3b181c;
    border-color: #f85149;
}}
QPushButton.DangerBtn:disabled {{
    color: #6e7681;
    border-color: #21262d;
    background-color: #161b22;
}}
QProgressBar {{
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 5px;
    height: 10px;
    text-align: center;
    font-size: 10px;
    color: #ffffff;
}}
QProgressBar::chunk {{
    background-color: #f97316;
    border-radius: 4px;
}}
QCheckBox, QRadioButton {{
    spacing: 9px;
    color: #e6edf3;
    min-height: 24px;
    padding: 2px 0px;
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border: 1.5px solid #484f58;
    border-radius: 4px;
    background-color: #0d1117;
}}
QCheckBox::indicator:hover {{
    border-color: #f97316;
}}
QCheckBox::indicator:checked {{
    background-color: #f97316;
    border-color: #f97316;
    image: url("{check_url}");
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border: 1.5px solid #484f58;
    border-radius: 9px;
    background-color: #0d1117;
}}
QRadioButton::indicator:hover {{
    border-color: #f97316;
}}
QRadioButton::indicator:checked {{
    width: 8px;
    height: 8px;
    border: 5px solid #f97316;
    border-radius: 9px;
    background-color: #ffffff;
}}
QListWidget {{
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 8px;
    padding: 4px;
    color: #e6edf3;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background-color: #21262d;
}}
"""


class FlowLayout(QLayout):
    """Layout fluido para que chips/atalhos quebrem de linha automaticamente."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6) -> None:
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h = eff.x(), eff.y(), 0

        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + hint.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y() + m.bottom()


def build_app_pixmap(size: int = 128) -> QPixmap:
    """Desenha um ícone vetorial minimalista (escudo + olho discreto)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#1f2937"))
    grad.setColorAt(1.0, QColor("#0d1117"))
    painter.setBrush(grad)
    painter.setPen(QPen(QColor("#f97316"), max(2, size // 28)))
    margin = size * 0.06
    painter.drawRoundedRect(
        margin, margin, size - 2 * margin, size - 2 * margin, size * 0.24, size * 0.24
    )

    shield = QPainterPath()
    cx = size / 2
    shield.moveTo(cx, size * 0.20)
    shield.lineTo(size * 0.78, size * 0.31)
    shield.cubicTo(size * 0.78, size * 0.57, size * 0.65, size * 0.74, cx, size * 0.84)
    shield.cubicTo(size * 0.35, size * 0.74, size * 0.22, size * 0.57, size * 0.22, size * 0.31)
    shield.closeSubpath()

    shield_grad = QLinearGradient(0, size * 0.2, 0, size * 0.84)
    shield_grad.setColorAt(0.0, QColor("#fb923c"))
    shield_grad.setColorAt(1.0, QColor("#ea580c"))
    painter.setBrush(shield_grad)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPath(shield)

    painter.setBrush(QColor("#0d1117"))
    painter.drawEllipse(int(cx - size * 0.13), int(size * 0.42), int(size * 0.26), int(size * 0.20))
    painter.setBrush(QColor("#f0f6fc"))
    painter.drawEllipse(int(cx - size * 0.05), int(size * 0.47), int(size * 0.10), int(size * 0.10))

    painter.end()
    return pixmap


def ensure_ico_file(target_path: Path = ICON_PATH) -> Path | None:
    """Gera arquivo .ico válido (PNG embutido) para o executável e atalhos Windows."""
    try:
        pixmap = build_app_pixmap(128)
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buf, "PNG")
        buf.close()
        png_bytes = bytes(ba)

        header = struct.pack("<HHH", 0, 1, 1)
        entry = struct.pack("<BBBBHHII", 128, 128, 0, 0, 1, 32, len(png_bytes), 6 + 16)
        target_path.write_bytes(header + entry + png_bytes)
        return target_path
    except Exception:
        return None


def _pythonw_executable() -> str:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return str(pyw if pyw.exists() else exe)


def _worker_command(cfg_file: Path, status_file: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [
            sys.executable,
            "--worker",
            str(cfg_file),
            "--status",
            str(status_file),
        ]
    return [
        _pythonw_executable(),
        str(Path(__file__).resolve()),
        "--worker",
        str(cfg_file),
        "--status",
        str(status_file),
    ]


class FastUpdateCheckThread(QThread):
    finished_check = Signal(object, object)

    def run(self) -> None:
        cam_res = check_camoufox_update_fast()
        app_res = check_app_update_fast()
        self.finished_check.emit(cam_res, app_res)


class CamoufoxDownloadThread(QThread):
    progress = Signal(int, str)
    finished_install = Signal(bool, str)

    def __init__(self, check_res: UpdateCheckResult, ensure_geoip_db: bool = False) -> None:
        super().__init__()
        self.check_res = check_res
        self.ensure_geoip_db = ensure_geoip_db
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        ok, msg = install_camoufox_release(
            self.check_res,
            progress_cb=lambda pct, text: self.progress.emit(pct, text),
            cancel_event=self.cancel_event,
            ensure_geoip_db=self.ensure_geoip_db,
        )
        self.finished_install.emit(ok, msg)


@dataclass
class ActiveSession:
    session_id: str
    label: str
    process: subprocess.Popen
    config_file: Path
    status_file: Path
    last_state: str = "starting"
    last_message: str = "Iniciando navegador..."


class SessionItemWidget(QWidget):
    """Linha customizada da lista de sessões abertas com botão de fechar."""

    def __init__(self, session_id: str, title: str, subtitle: str, on_close) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)

        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setStyleSheet("font-weight: 600; color: #f0f6fc;")
        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setStyleSheet("font-size: 11.5px; color: #8b949e;")
        text_box.addWidget(self.lbl_title)
        text_box.addWidget(self.lbl_sub)

        btn_close = QPushButton("Fechar")
        btn_close.setProperty("class", "DangerBtn")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(lambda: on_close(session_id))

        layout.addLayout(text_box, stretch=1)
        layout.addWidget(btn_close)


class StealthLauncherWindow(QMainWindow):
    """Janela principal responsiva do aplicativo Windows Navegador Stealth."""

    def __init__(self, auto_check_updates: bool = True) -> None:
        super().__init__()
        ensure_directories()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} — Anti-Rastreamento")
        self.setMinimumSize(680, 560)
        self.resize(820, 905)

        self.app_icon = QIcon(build_app_pixmap(128))
        self.setWindowIcon(self.app_icon)
        if not ICON_PATH.exists():
            ensure_ico_file()

        self.sessions: dict[str, ActiveSession] = {}
        self.session_counter = 0
        self.check_thread: FastUpdateCheckThread | None = None
        self.download_thread: CamoufoxDownloadThread | None = None
        self.pending_update: UpdateCheckResult | None = None
        self.pending_app_update: AppUpdateResult | None = None

        self._build_ui()
        self._load_config_into_ui(load_saved_config())
        self._render_sessions_list()

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_sessions)
        self.poll_timer.start(450)

        if auto_check_updates:
            QTimer.singleShot(200, self._start_fast_update_check)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootWidget")
        self.setCentralWidget(root)

        outer_layout = QVBoxLayout(root)
        outer_layout.setContentsMargins(16, 14, 16, 12)
        outer_layout.setSpacing(10)

        # --- Cabeçalho fixo no topo ---
        header_card = QFrame()
        header_card.setProperty("class", "Card")
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(16, 13, 16, 13)

        icon_label = QLabel()
        icon_label.setPixmap(build_app_pixmap(48))
        icon_label.setFixedSize(48, 48)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_title = QLabel(f"{APP_NAME}  v{APP_VERSION}")
        lbl_title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        lbl_title.setStyleSheet("color: #ffffff;")
        lbl_sub = QLabel("Navegador anti-rastreamento Camoufox • Perfis isolados e atualização rápida")
        lbl_sub.setProperty("class", "Muted")
        lbl_sub.setWordWrap(True)
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)

        self.btn_launch = QPushButton("Abrir Navegador")
        self.btn_launch.setObjectName("LaunchBtn")
        self.btn_launch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_launch.setMinimumWidth(185)
        self.btn_launch.clicked.connect(self._on_launch_clicked)

        header_layout.addWidget(icon_label)
        header_layout.addSpacing(10)
        header_layout.addLayout(title_col, stretch=1)
        header_layout.addWidget(self.btn_launch)
        outer_layout.addWidget(header_card)

        # --- Área rolável responsiva para os cards ---
        scroll = QScrollArea()
        scroll.setObjectName("MainScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scroll_content = QWidget()
        scroll_content.setObjectName("ScrollContent")
        main_layout = QVBoxLayout(scroll_content)
        main_layout.setContentsMargins(0, 0, 4, 0)
        main_layout.setSpacing(8)

        # --- Barra de Atualização Rápida ---
        upd_card = QFrame()
        upd_card.setProperty("class", "Card")
        upd_layout = QVBoxLayout(upd_card)
        upd_layout.setContentsMargins(14, 10, 14, 10)
        upd_layout.setSpacing(6)

        upd_row = QHBoxLayout()
        upd_row.setSpacing(8)
        current_ver, _ = get_installed_camoufox_info()
        initial_ver_txt = (
            f"Camoufox v{current_ver} pronto • checando novidades..."
            if current_ver
            else "Camoufox não instalado • verificando versão mais recente..."
        )
        self.lbl_camoufox_ver = QLabel(initial_ver_txt)
        self.lbl_camoufox_ver.setWordWrap(True)
        self.lbl_camoufox_ver.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_camoufox_ver.setStyleSheet("color: #c9d1d9; font-size: 12.5px;")

        self.btn_app_update = QPushButton("Atualizar App")
        self.btn_app_update.setVisible(False)
        self.btn_app_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_app_update.clicked.connect(self._on_open_app_update)

        self.btn_apply_update = QPushButton("Atualizar Navegador")
        self.btn_apply_update.setObjectName("UpdateNowBtn")
        self.btn_apply_update.setVisible(False)
        self.btn_apply_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_update.clicked.connect(self._start_camoufox_download)

        self.btn_cancel_download = QPushButton("Cancelar")
        self.btn_cancel_download.setProperty("class", "DangerBtn")
        self.btn_cancel_download.setVisible(False)
        self.btn_cancel_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel_download.clicked.connect(self._cancel_camoufox_download)

        self.btn_check_update = QPushButton("Verificar Atualizações")
        self.btn_check_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_update.clicked.connect(self._start_fast_update_check)

        upd_row.addWidget(self.lbl_camoufox_ver, stretch=1)
        upd_row.addWidget(self.btn_app_update)
        upd_row.addWidget(self.btn_apply_update)
        upd_row.addWidget(self.btn_cancel_download)
        upd_row.addWidget(self.btn_check_update)
        upd_layout.addLayout(upd_row)

        self.update_progress = QProgressBar()
        self.update_progress.setRange(0, 100)
        self.update_progress.setVisible(False)
        upd_layout.addWidget(self.update_progress)
        main_layout.addWidget(upd_card)

        # --- URL Inicial + Atalhos fluidos ---
        url_card = QFrame()
        url_card.setProperty("class", "Card")
        url_layout = QVBoxLayout(url_card)
        url_layout.setContentsMargins(14, 10, 14, 10)
        url_layout.setSpacing(6)

        lbl_url = QLabel("URL Inicial")
        lbl_url.setProperty("class", "SectionTitle")
        url_layout.addWidget(lbl_url)

        self.txt_url = QLineEdit()
        self.txt_url.setPlaceholderText("https://duckduckgo.com")
        url_layout.addWidget(self.txt_url)

        chips_container = QWidget()
        chips_flow = FlowLayout(chips_container, margin=0, h_spacing=6, v_spacing=6)
        lbl_chips = QLabel("Atalhos:")
        lbl_chips.setProperty("class", "Muted")
        lbl_chips.setContentsMargins(0, 4, 4, 0)
        chips_flow.addWidget(lbl_chips)
        for label, url in QUICK_URLS:
            chip = QPushButton(label)
            chip.setProperty("class", "ChipBtn")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _=False, u=url: self.txt_url.setText(u))
            chips_flow.addWidget(chip)
        url_layout.addWidget(chips_container)
        main_layout.addWidget(url_card)

        # --- Modo de Privacidade e Perfis ---
        mode_card = QFrame()
        mode_card.setProperty("class", "Card")
        mode_layout = QVBoxLayout(mode_card)
        mode_layout.setContentsMargins(14, 10, 14, 10)
        mode_layout.setSpacing(6)

        lbl_mode = QLabel("Modo de Privacidade e Perfil")
        lbl_mode.setProperty("class", "SectionTitle")
        mode_layout.addWidget(lbl_mode)

        self.mode_group = QButtonGroup(self)
        self.rb_disposable = QRadioButton("Sessão Limpa (Descartável — sem rastros ao fechar)")
        self.rb_profile = QRadioButton("Perfil Salvo (mantém logins e cookies isolados)")
        self.mode_group.addButton(self.rb_disposable)
        self.mode_group.addButton(self.rb_profile)
        self.rb_disposable.toggled.connect(self._update_profile_controls_state)
        mode_layout.addWidget(self.rb_disposable)
        mode_layout.addWidget(self.rb_profile)

        profile_row = QHBoxLayout()
        profile_row.setSpacing(8)
        self.cmb_profile = QComboBox()
        self.btn_new_profile = QPushButton("+ Novo Perfil")
        self.btn_clear_profile = QPushButton("Limpar Dados")
        self.btn_del_profile = QPushButton("Excluir")
        self.btn_del_profile.setProperty("class", "DangerBtn")

        for b in (self.btn_new_profile, self.btn_clear_profile, self.btn_del_profile):
            b.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_new_profile.clicked.connect(self._on_new_profile)
        self.btn_clear_profile.clicked.connect(self._on_clear_profile)
        self.btn_del_profile.clicked.connect(self._on_delete_profile)

        profile_row.addWidget(QLabel("Perfil:"))
        profile_row.addWidget(self.cmb_profile, stretch=1)
        profile_row.addWidget(self.btn_new_profile)
        profile_row.addWidget(self.btn_clear_profile)
        profile_row.addWidget(self.btn_del_profile)
        mode_layout.addLayout(profile_row)
        main_layout.addWidget(mode_card)

        # --- Proteções Anti-Rastreamento & Proxy ---
        prot_card = QFrame()
        prot_card.setProperty("class", "Card")
        prot_layout = QVBoxLayout(prot_card)
        prot_layout.setContentsMargins(14, 10, 14, 10)
        prot_layout.setSpacing(8)

        lbl_prot = QLabel("Proteções Anti-Rastreamento & Fingerprint")
        lbl_prot.setProperty("class", "SectionTitle")
        prot_layout.addWidget(lbl_prot)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.chk_webrtc = QCheckBox("Bloquear WebRTC (evita vazamento de IP)")
        self.chk_canvas = QCheckBox("Ruído Canvas / WebGL (anti-fingerprint)")
        self.chk_humanize = QCheckBox("Movimento humanizado do cursor")
        self.chk_coop = QCheckBox("Bypass COOP (Turnstile / Cloudflare)")
        self.chk_geoip = QCheckBox("GeoIP automático (ajusta fuso e idioma pelo IP)")

        grid.addWidget(self.chk_webrtc, 0, 0)
        grid.addWidget(self.chk_canvas, 0, 1)
        grid.addWidget(self.chk_humanize, 1, 0)
        grid.addWidget(self.chk_coop, 1, 1)
        grid.addWidget(self.chk_geoip, 2, 0, 1, 2)
        prot_layout.addLayout(grid)

        fp_row = QHBoxLayout()
        fp_row.setSpacing(10)
        fp_row.addWidget(QLabel("Sistema simulado:"))
        self.cmb_os = QComboBox()
        self.cmb_os.addItem("Aleatório (Windows / macOS / Linux)", "aleatorio")
        self.cmb_os.addItem("Windows", "windows")
        self.cmb_os.addItem("macOS", "macos")
        self.cmb_os.addItem("Linux", "linux")
        fp_row.addWidget(self.cmb_os, stretch=1)

        fp_row.addSpacing(8)
        fp_row.addWidget(QLabel("Idioma:"))
        self.cmb_locale = QComboBox()
        self.cmb_locale.addItem("Português (pt-BR)", "pt-BR")
        self.cmb_locale.addItem("Inglês (en-US)", "en-US")
        self.cmb_locale.addItem("Automático", "auto")
        fp_row.addWidget(self.cmb_locale)
        prot_layout.addLayout(fp_row)

        proxy_row = QHBoxLayout()
        proxy_row.setSpacing(10)
        self.chk_proxy = QCheckBox("Usar Proxy:")
        self.chk_proxy.toggled.connect(self._update_proxy_state)
        self.txt_proxy = QLineEdit()
        self.txt_proxy.setPlaceholderText("http://usuario:senha@ip:porta  ou  ip:porta:usuario:senha")
        proxy_row.addWidget(self.chk_proxy)
        proxy_row.addWidget(self.txt_proxy, stretch=1)
        prot_layout.addLayout(proxy_row)

        main_layout.addWidget(prot_card)

        # --- Sessões Ativas ---
        sess_card = QFrame()
        sess_card.setProperty("class", "Card")
        sess_layout = QVBoxLayout(sess_card)
        sess_layout.setContentsMargins(14, 10, 14, 10)
        sess_layout.setSpacing(6)

        sess_header = QHBoxLayout()
        lbl_sess = QLabel("Navegadores Abertos")
        lbl_sess.setProperty("class", "SectionTitle")
        self.lbl_status_bar = QLabel(f"Dados: {DATA_DIR}")
        self.lbl_status_bar.setProperty("class", "Muted")
        self.lbl_status_bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_status_bar.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sess_header.addWidget(lbl_sess)
        sess_header.addWidget(self.lbl_status_bar, stretch=1)
        sess_layout.addLayout(sess_header)

        self.list_sessions = QListWidget()
        self.list_sessions.setMinimumHeight(88)
        self.list_sessions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        sess_layout.addWidget(self.list_sessions)
        main_layout.addWidget(sess_card, stretch=1)

        scroll.setWidget(scroll_content)
        outer_layout.addWidget(scroll, stretch=1)

        # --- Rodapé fixo ---
        footer = QHBoxLayout()
        self.btn_shortcut = QPushButton("Criar Atalho na Área de Trabalho")
        self.btn_shortcut.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_shortcut.clicked.connect(self._on_create_desktop_shortcut)

        lbl_tip = QLabel("Suporta múltiplas janelas simultâneas.")
        lbl_tip.setProperty("class", "Muted")

        footer.addWidget(self.btn_shortcut)
        footer.addStretch()
        footer.addWidget(lbl_tip)
        outer_layout.addLayout(footer)

    def _start_fast_update_check(self) -> None:
        if (self.check_thread and self.check_thread.isRunning()) or (
            self.download_thread and self.download_thread.isRunning()
        ):
            return
        self.btn_check_update.setEnabled(False)
        self.btn_apply_update.setVisible(False)
        self.lbl_camoufox_ver.setStyleSheet("color: #f59e0b; font-size: 12.5px;")
        self.lbl_camoufox_ver.setText("Verificando atualizações (checagem rápida)...")

        self.check_thread = FastUpdateCheckThread()
        self.check_thread.finished_check.connect(self._on_fast_check_finished)
        self.check_thread.start()

    def _on_fast_check_finished(self, cam_res: UpdateCheckResult, app_res: AppUpdateResult) -> None:
        self.btn_check_update.setEnabled(True)
        self.pending_update = cam_res
        self.pending_app_update = app_res

        if app_res.update_available and app_res.latest_version:
            self.btn_app_update.setText(f"App v{app_res.latest_version} disponível")
            self.btn_app_update.setVisible(True)
        else:
            self.btn_app_update.setVisible(False)

        if cam_res.needs_install and cam_res.candidate is not None:
            self._start_camoufox_download()
            return

        if cam_res.ok and cam_res.update_available and cam_res.candidate is not None:
            self.lbl_camoufox_ver.setStyleSheet("color: #60a5fa; font-size: 12.5px; font-weight: 500;")
            self.lbl_camoufox_ver.setText(cam_res.message)
            self.btn_apply_update.setText(f"Atualizar para v{cam_res.latest_version}")
            self.btn_apply_update.setVisible(True)
        elif cam_res.ok:
            self.lbl_camoufox_ver.setStyleSheet("color: #3fb950; font-size: 12.5px; font-weight: 500;")
            self.lbl_camoufox_ver.setText(cam_res.message)
            self.btn_apply_update.setVisible(False)
        else:
            self.lbl_camoufox_ver.setStyleSheet("color: #f85149; font-size: 12.5px;")
            self.lbl_camoufox_ver.setText(cam_res.message)

    def _start_camoufox_download(self) -> None:
        if not self.pending_update or not self.pending_update.candidate:
            return
        if self.download_thread and self.download_thread.isRunning():
            return

        self.btn_apply_update.setVisible(False)
        self.btn_check_update.setEnabled(False)
        self.btn_cancel_download.setVisible(True)
        self.update_progress.setValue(0)
        self.update_progress.setVisible(True)
        self.lbl_camoufox_ver.setStyleSheet("color: #f59e0b; font-size: 12.5px; font-weight: 500;")

        self.download_thread = CamoufoxDownloadThread(
            self.pending_update,
            ensure_geoip_db=self.chk_geoip.isChecked(),
        )
        self.download_thread.progress.connect(self._on_download_progress)
        self.download_thread.finished_install.connect(self._on_download_finished)
        self.download_thread.start()

    def _cancel_camoufox_download(self) -> None:
        if self.download_thread and self.download_thread.isRunning():
            self.download_thread.cancel()
            self.btn_cancel_download.setEnabled(False)
            self.lbl_camoufox_ver.setText("Cancelando download...")

    def _on_download_progress(self, pct: int, text: str) -> None:
        self.update_progress.setValue(max(0, min(100, pct)))
        self.lbl_camoufox_ver.setText(text)

    def _on_download_finished(self, ok: bool, msg: str) -> None:
        self.update_progress.setVisible(False)
        self.btn_cancel_download.setVisible(False)
        self.btn_cancel_download.setEnabled(True)
        self.btn_check_update.setEnabled(True)

        if ok:
            self.lbl_camoufox_ver.setStyleSheet("color: #3fb950; font-size: 12.5px; font-weight: 500;")
            self.lbl_camoufox_ver.setText(msg)
            self.btn_apply_update.setVisible(False)
        else:
            current_ver, _ = get_installed_camoufox_info()
            self.lbl_camoufox_ver.setStyleSheet("color: #f85149; font-size: 12.5px;")
            self.lbl_camoufox_ver.setText(msg)
            if current_ver and self.pending_update and self.pending_update.update_available:
                self.btn_apply_update.setVisible(True)

    def _on_open_app_update(self) -> None:
        if not self.pending_app_update:
            return
        url = self.pending_app_update.setup_url or self.pending_app_update.release_url
        if url:
            webbrowser.open(url)

    def _refresh_profiles(self, select_name: str | None = None) -> None:
        current = select_name or self.cmb_profile.currentText()
        profiles = list_profiles()
        self.cmb_profile.clear()
        self.cmb_profile.addItems(profiles)
        if current in profiles:
            self.cmb_profile.setCurrentText(current)

    def _load_config_into_ui(self, cfg: BrowserLaunchConfig) -> None:
        self.txt_url.setText(cfg.url)
        self._refresh_profiles(cfg.profile_name)

        if cfg.session_mode == "perfil":
            self.rb_profile.setChecked(True)
        else:
            self.rb_disposable.setChecked(True)

        self.chk_webrtc.setChecked(cfg.block_webrtc)
        self.chk_canvas.setChecked(cfg.canvas_noise)
        self.chk_humanize.setChecked(cfg.humanize)
        self.chk_coop.setChecked(cfg.disable_coop)
        self.chk_geoip.setChecked(cfg.geoip)

        os_idx = self.cmb_os.findData(cfg.os_spoof)
        if os_idx >= 0:
            self.cmb_os.setCurrentIndex(os_idx)

        loc_idx = self.cmb_locale.findData(cfg.locale)
        if loc_idx >= 0:
            self.cmb_locale.setCurrentIndex(loc_idx)

        self.chk_proxy.setChecked(cfg.use_proxy)
        self.txt_proxy.setText(cfg.proxy_raw)
        self._update_profile_controls_state()
        self._update_proxy_state()

    def _read_config_from_ui(self) -> BrowserLaunchConfig:
        return BrowserLaunchConfig(
            url=normalize_url(self.txt_url.text()),
            session_mode="perfil" if self.rb_profile.isChecked() else "descartavel",
            profile_name=self.cmb_profile.currentText() or "padrao",
            os_spoof=self.cmb_os.currentData() or "aleatorio",
            locale=self.cmb_locale.currentData() or "pt-BR",
            block_webrtc=self.chk_webrtc.isChecked(),
            canvas_noise=self.chk_canvas.isChecked(),
            humanize=self.chk_humanize.isChecked(),
            disable_coop=self.chk_coop.isChecked(),
            geoip=self.chk_geoip.isChecked(),
            use_proxy=self.chk_proxy.isChecked(),
            proxy_raw=self.txt_proxy.text().strip(),
        )

    def _update_profile_controls_state(self) -> None:
        is_profile = self.rb_profile.isChecked()
        for w in (self.cmb_profile, self.btn_new_profile, self.btn_clear_profile, self.btn_del_profile):
            w.setEnabled(is_profile)

    def _update_proxy_state(self) -> None:
        self.txt_proxy.setEnabled(self.chk_proxy.isChecked())

    def _on_new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Novo Perfil", "Nome do perfil isolado:")
        if not ok or not name.strip():
            return
        created, result = create_profile(name)
        if not created:
            QMessageBox.warning(self, "Perfil", result)
            return
        self._refresh_profiles(result)
        self.lbl_status_bar.setText(f"Perfil '{result}' criado.")

    def _on_clear_profile(self) -> None:
        name = self.cmb_profile.currentText()
        if not name:
            return
        ans = QMessageBox.question(
            self,
            "Limpar Dados do Perfil",
            f"Apagar cookies, cache e histórico do perfil '{name}'?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        ok, msg = clear_profile_data(name)
        if not ok:
            QMessageBox.warning(self, "Erro", msg)
        else:
            self.lbl_status_bar.setText(msg)

    def _on_delete_profile(self) -> None:
        name = self.cmb_profile.currentText()
        if not name:
            return
        if len(list_profiles()) <= 1:
            QMessageBox.information(self, "Perfil", "Mantenha pelo menos um perfil ou use 'Limpar Dados'.")
            return
        ans = QMessageBox.question(
            self,
            "Excluir Perfil",
            f"Excluir permanentemente o perfil '{name}' e todos os seus dados?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        ok, msg = delete_profile(name)
        if not ok:
            QMessageBox.warning(self, "Erro", msg)
        else:
            self._refresh_profiles()
            self.lbl_status_bar.setText(msg)

    def _on_launch_clicked(self) -> None:
        if (
            self.download_thread
            and self.download_thread.isRunning()
            and not get_installed_camoufox_info()[0]
        ):
            QMessageBox.information(
                self,
                "Download em andamento",
                "Aguarde o download inicial do Camoufox terminar antes de abrir o navegador.",
            )
            return

        cfg = self._read_config_from_ui()
        if cfg.use_proxy:
            _, err = parse_proxy_string(cfg.proxy_raw)
            if err:
                QMessageBox.warning(self, "Proxy inválido", err)
                return

        save_config(cfg)
        self._spawn_worker(cfg)

    def _spawn_worker(self, cfg: BrowserLaunchConfig) -> None:
        ensure_directories()
        self.session_counter += 1
        sid = uuid.uuid4().hex[:8]
        cfg_file = Path(tempfile.gettempdir()) / f"camoufox_cfg_{sid}.json"
        status_file = LOGS_DIR / f"status_{sid}.json"

        cfg_file.write_text(json.dumps(cfg.to_dict(), ensure_ascii=False), encoding="utf-8")

        cmd = _worker_command(cfg_file, status_file)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as exc:
            QMessageBox.critical(self, "Erro ao iniciar", f"Não foi possível iniciar o processo:\n{exc}")
            return

        modo = f"Perfil: {cfg.profile_name}" if cfg.session_mode == "perfil" else "Sessão Limpa"
        os_txt = cfg.os_spoof.capitalize()
        proxy_txt = " • Proxy ativo" if cfg.use_proxy else ""
        label = f"#{self.session_counter} • {modo} ({os_txt}{proxy_txt})"

        self.sessions[sid] = ActiveSession(
            session_id=sid,
            label=label,
            process=proc,
            config_file=cfg_file,
            status_file=status_file,
        )
        self._render_sessions_list()
        self.lbl_status_bar.setText(f"Iniciando {label}...")

    def _close_session(self, sid: str) -> None:
        sess = self.sessions.get(sid)
        if not sess:
            return
        if sess.process.poll() is None:
            try:
                sess.process.terminate()
            except OSError:
                pass
        self._cleanup_session(sid)
        self._render_sessions_list()
        self.lbl_status_bar.setText(f"Sessão encerrada: {sess.label}")

    def _cleanup_session(self, sid: str) -> None:
        sess = self.sessions.pop(sid, None)
        if not sess:
            return
        for p in (sess.config_file, sess.status_file):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass

    def _poll_sessions(self) -> None:
        changed = False
        finished_ids: list[str] = []

        for sid, sess in list(self.sessions.items()):
            if sess.status_file.exists():
                try:
                    data = json.loads(sess.status_file.read_text(encoding="utf-8"))
                    state = data.get("state", sess.last_state)
                    msg = data.get("message", sess.last_message)
                    if state != sess.last_state or msg != sess.last_message:
                        sess.last_state = state
                        sess.last_message = msg
                        changed = True
                except (OSError, ValueError):
                    pass

            ret = sess.process.poll()
            if ret is not None:
                if sess.last_state == "error" and sess.last_message:
                    QMessageBox.critical(
                        self,
                        "Falha ao abrir navegador",
                        f"Sessão {sess.label} falhou:\n\n{sess.last_message}",
                    )
                    self.lbl_status_bar.setText("Erro ao iniciar sessão.")
                else:
                    self.lbl_status_bar.setText(f"Fechado: {sess.label}")
                finished_ids.append(sid)
                changed = True

        for sid in finished_ids:
            self._cleanup_session(sid)

        if changed:
            self._render_sessions_list()

    def _render_sessions_list(self) -> None:
        self.list_sessions.clear()
        if not self.sessions:
            placeholder = QListWidgetItem("Nenhuma janela aberta no momento. Clique em 'Abrir Navegador' acima.")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_sessions.addItem(placeholder)
            return

        for sid, sess in self.sessions.items():
            item = QListWidgetItem()
            widget = SessionItemWidget(
                session_id=sid,
                title=sess.label,
                subtitle=f"PID {sess.process.pid} • {sess.last_message}",
                on_close=self._close_session,
            )
            item.setSizeHint(widget.sizeHint())
            self.list_sessions.addItem(item)
            self.list_sessions.setItemWidget(item, widget)

    def _on_create_desktop_shortcut(self) -> None:
        options = [
            "Painel do Aplicativo (escolher opções antes de abrir)",
            "1-Clique Direto (abre o navegador limpo imediatamente)",
        ]
        choice, ok = QInputDialog.getItem(
            self,
            "Atalho na Área de Trabalho",
            "Como você quer que o atalho funcione ao clicar?",
            options,
            0,
            False,
        )
        if not ok:
            return

        direct_mode = choice == options[1]
        shortcut_name = "Navegador Stealth (1-Clique).lnk" if direct_mode else "Navegador Stealth.lnk"

        if getattr(sys, "frozen", False):
            target_path = sys.executable
            args = "--direto" if direct_mode else ""
        else:
            target_path = _pythonw_executable()
            script_str = str(Path(__file__).resolve())
            args = f'"{script_str}" --direto' if direct_mode else f'"{script_str}"'

        ico = ensure_ico_file()
        icon_loc = str(ico) if ico and ico.exists() else target_path

        ps_script = (
            "$WshShell = New-Object -ComObject WScript.Shell; "
            "$Desktop = [Environment]::GetFolderPath('Desktop'); "
            f"$Shortcut = $WshShell.CreateShortcut((Join-Path $Desktop '{shortcut_name}')); "
            f"$Shortcut.TargetPath = '{target_path.replace(chr(39), chr(39)*2)}'; "
            f"$Shortcut.Arguments = '{args.replace(chr(39), chr(39)*2)}'; "
            f"$Shortcut.WorkingDirectory = '{str(BASE_DIR).replace(chr(39), chr(39)*2)}'; "
            f"$Shortcut.IconLocation = '{icon_loc.replace(chr(39), chr(39)*2)}'; "
            "$Shortcut.Description = 'Abrir Navegador Anti-Rastreamento (Camoufox)'; "
            "$Shortcut.Save()"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                check=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            QMessageBox.information(
                self,
                "Atalho Criado",
                f"Atalho '{shortcut_name}' criado na sua Área de Trabalho!",
            )
        except Exception as exc:
            QMessageBox.warning(self, "Erro", f"Não foi possível criar o atalho:\n{exc}")

    def closeEvent(self, event) -> None:
        save_config(self._read_config_from_ui())
        super().closeEvent(event)


def run_uninstaller() -> int:
    """Desinstalador nativo chamado por Configurações -> Aplicativos do Windows."""
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(get_dark_stylesheet())

    msg = QMessageBox()
    msg.setWindowTitle(f"Desinstalar {APP_NAME}")
    msg.setWindowIcon(QIcon(build_app_pixmap(128)))
    msg.setText(f"Deseja desinstalar o {APP_NAME} v{APP_VERSION}?")
    msg.setInformativeText(f"Pasta do aplicativo:\n{INSTALL_DIR}")
    chk_data = QCheckBox(f"Remover também perfis e configurações salvos ({DATA_DIR})")
    msg.setCheckBox(chk_data)
    msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    msg.setDefaultButton(QMessageBox.StandardButton.No)

    if msg.exec() != QMessageBox.StandardButton.Yes:
        return 0

    remove_user_data = chk_data.isChecked()

    if getattr(sys, "frozen", False):
        subprocess.run(
            ["taskkill", "/F", "/IM", "NavegadorStealth.exe", "/FI", f"PID ne {os.getpid()}"],
            creationflags=subprocess.CREATE_NO_WINDOW,
            check=False,
        )

    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for lnk in (
        desktop / "Navegador Stealth.lnk",
        desktop / "Navegador Stealth (1-Clique).lnk",
        start_menu / "Navegador Stealth.lnk",
        start_menu / "Navegador Stealth" / "Navegador Stealth.lnk",
        start_menu / "Navegador Stealth" / "Desinstalar Navegador Stealth.lnk",
    ):
        try:
            if lnk.exists():
                lnk.unlink()
        except OSError:
            pass
    try:
        sm_folder = start_menu / "Navegador Stealth"
        if sm_folder.exists() and not any(sm_folder.iterdir()):
            sm_folder.rmdir()
    except OSError:
        pass

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH)
    except OSError:
        pass

    if remove_user_data and DATA_DIR.exists() and DATA_DIR != INSTALL_DIR:
        shutil.rmtree(DATA_DIR, ignore_errors=True)

    if getattr(sys, "frozen", False):
        subprocess.Popen(
            ["cmd.exe", "/c", f'timeout /t 2 /nobreak >nul & rmdir /s /q "{INSTALL_DIR}"'],
            cwd=tempfile.gettempdir(),
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    QMessageBox.information(
        None,
        f"Desinstalar {APP_NAME}",
        f"{APP_NAME} foi desinstalado com sucesso.",
    )
    return 0


def _run_worker_from_args(cfg_path: str, status_path: str | None) -> int:
    cfg_file = Path(cfg_path)
    status_file = Path(status_path) if status_path else None
    try:
        raw = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
        cfg = BrowserLaunchConfig.from_dict(raw)
    except Exception as exc:
        if status_file:
            status_file.write_text(
                json.dumps({"state": "error", "message": f"Configuração inválida: {exc}"}),
                encoding="utf-8",
            )
        return 2
    return run_browser_session(cfg, status_file=status_file)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} (Windows)")
    parser.add_argument("--worker", help="Executa uma sessão isolada a partir de um JSON")
    parser.add_argument("--status", help="Arquivo de status da sessão worker")
    parser.add_argument("--direto", action="store_true", help="Abre o navegador direto sem exibir o painel")
    parser.add_argument("--uninstall", action="store_true", help="Desinstala o aplicativo do Windows")
    args = parser.parse_args(argv)

    if args.worker:
        return _run_worker_from_args(args.worker, args.status)

    if args.uninstall:
        return run_uninstaller()

    if args.direto:
        cfg = load_saved_config()
        cfg.session_mode = "descartavel"
        return run_browser_session(cfg)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(get_dark_stylesheet())

    window = StealthLauncherWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
