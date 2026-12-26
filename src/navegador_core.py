"""
Núcleo Windows-only de gerenciamento de perfis, proxies, auto-atualização
rápida do Camoufox e lançamento de sessões anti-rastreamento.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

APP_NAME = "Navegador Stealth"
APP_VERSION = "1.0.1"
GITHUB_REPO = "flintphp/navegador-stealth"


def get_install_dir() -> Path:
    """Retorna a pasta onde o executável (ou projeto) está localizado."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve().parent
    return here.parent if here.name.lower() == "src" else here


def get_data_dir() -> Path:
    """
    Retorna a pasta de dados do usuário (perfis, configurações e logs).
    Quando instalado como app Windows, usa %LOCALAPPDATA%\\NavegadorStealth
    para preservar perfis durante atualizações e evitar problemas de permissão.
    """
    install_dir = get_install_dir()
    if getattr(sys, "frozen", False) and not (install_dir / "portable.flag").exists():
        local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        return local_app / "NavegadorStealth"
    return install_dir


INSTALL_DIR = get_install_dir()
BASE_DIR = INSTALL_DIR  # Alias compatível para ícone e recursos do executável
DATA_DIR = get_data_dir()
PROFILES_DIR = DATA_DIR / "perfis"
CONFIG_PATH = DATA_DIR / "navegador_config.json"
LOGS_DIR = DATA_DIR / "logs"

QUICK_URLS: list[tuple[str, str]] = [
    ("DuckDuckGo", "https://duckduckgo.com"),
    ("Google", "https://www.google.com"),
    ("BrowserLeaks", "https://browserleaks.com/canvas"),
    ("CreepJS", "https://abrahamjuliot.github.io/creepjs/"),
    ("Pixelscan", "https://pixelscan.net"),
    ("Whoer", "https://whoer.net"),
]


@dataclass
class BrowserLaunchConfig:
    """Configuração de lançamento para uma instância do Camoufox."""

    url: str = "https://duckduckgo.com"
    session_mode: str = "descartavel"  # "descartavel" | "perfil"
    profile_name: str = "padrao"
    os_spoof: str = "aleatorio"  # "aleatorio" | "windows" | "macos" | "linux"
    locale: str = "pt-BR"  # "pt-BR" | "en-US" | "auto"
    block_webrtc: bool = True
    canvas_noise: bool = True
    humanize: bool = True
    disable_coop: bool = True
    geoip: bool = False
    use_proxy: bool = False
    proxy_raw: str = ""
    extra_prefs: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BrowserLaunchConfig":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class UpdateCheckResult:
    """Resultado da verificação rápida de atualização do Camoufox."""

    ok: bool
    needs_install: bool
    update_available: bool
    current_version: str | None
    latest_version: str | None
    asset_size: int | None
    message: str
    candidate: Any = None
    repo_config: Any = None
    repo_name: str = "official"


@dataclass
class AppUpdateResult:
    """Resultado da verificação de nova versão do próprio aplicativo no GitHub."""

    update_available: bool
    latest_version: str | None
    release_url: str | None
    setup_url: str | None


def ensure_directories() -> None:
    """Garante que os diretórios de dados do usuário existam."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)


def sanitize_profile_name(name: str) -> str:
    """Normaliza o nome do perfil para um nome de pasta seguro."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.strip()).strip("_")
    return cleaned or "padrao"


def list_profiles() -> list[str]:
    """Lista todos os perfis isolados salvos na pasta de dados do aplicativo."""
    ensure_directories()
    names = [item.name for item in sorted(PROFILES_DIR.iterdir()) if item.is_dir()]
    if not names:
        default_dir = PROFILES_DIR / "padrao"
        default_dir.mkdir(parents=True, exist_ok=True)
        names.append("padrao")
    return names


def resolve_profile_dir(profile_name: str) -> Path:
    """Retorna o caminho físico da pasta do perfil."""
    ensure_directories()
    safe_name = sanitize_profile_name(profile_name)
    path = PROFILES_DIR / safe_name
    path.mkdir(parents=True, exist_ok=True)
    return path


def create_profile(profile_name: str) -> tuple[bool, str]:
    """Cria uma nova pasta de perfil isolado."""
    ensure_directories()
    safe = sanitize_profile_name(profile_name)
    target = PROFILES_DIR / safe
    if target.exists():
        return False, f"O perfil '{safe}' já existe."
    target.mkdir(parents=True, exist_ok=True)
    return True, safe


def delete_profile(profile_name: str) -> tuple[bool, str]:
    """Remove permanentemente um perfil salvo."""
    safe = sanitize_profile_name(profile_name)
    target = PROFILES_DIR / safe
    if not target.exists():
        return False, f"Perfil '{safe}' não encontrado."
    try:
        shutil.rmtree(target)
        return True, f"Perfil '{safe}' removido."
    except OSError as exc:
        return False, f"Não foi possível remover '{safe}': {exc}"


def clear_profile_data(profile_name: str) -> tuple[bool, str]:
    """Apaga cookies, cache e histórico de um perfil mantendo-o disponível."""
    ok, msg = delete_profile(profile_name)
    if not ok:
        return ok, msg
    resolve_profile_dir(profile_name)
    return True, f"Dados do perfil '{sanitize_profile_name(profile_name)}' limpos."


def load_saved_config() -> BrowserLaunchConfig:
    """Carrega a última configuração salva pelo usuário."""
    if not CONFIG_PATH.exists():
        return BrowserLaunchConfig()
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            return BrowserLaunchConfig.from_dict(raw)
    except (OSError, ValueError):
        pass
    return BrowserLaunchConfig()


def save_config(cfg: BrowserLaunchConfig) -> None:
    """Salva a configuração atual em %LOCALAPPDATA%\\NavegadorStealth."""
    ensure_directories()
    try:
        CONFIG_PATH.write_text(
            json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def normalize_url(url: str) -> str:
    """Garante protocolo válido na URL inicial (preservando URLs about:)."""
    cleaned = (url or "").strip()
    if not cleaned:
        return "https://duckduckgo.com"
    if cleaned.lower().startswith("about:"):
        return cleaned
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", cleaned):
        return f"https://{cleaned}"
    return cleaned


def parse_proxy_string(proxy_raw: str) -> tuple[dict[str, str] | None, str | None]:
    """Converte formatos comuns de proxy para o dicionário aceito pelo Camoufox."""
    raw = (proxy_raw or "").strip()
    if not raw:
        return None, "Informe um endereço de proxy."

    if "://" not in raw:
        parts = raw.split(":")
        if len(parts) == 2:
            host, port = parts[0].strip(), parts[1].strip()
            if not host or not port.isdigit():
                return None, "Proxy inválido. Use host:porta (ex: 127.0.0.1:8080)."
            return {"server": f"http://{host}:{port}"}, None
        if len(parts) == 4:
            host, port, user, password = (p.strip() for p in parts)
            if not host or not port.isdigit():
                return None, "Proxy inválido. Use host:porta:usuario:senha."
            return {
                "server": f"http://{host}:{port}",
                "username": user,
                "password": password,
            }, None
        return None, (
            "Formato de proxy não reconhecido. Use host:porta, "
            "host:porta:usuario:senha ou protocolo://usuario:senha@host:porta."
        )

    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https", "socks4", "socks5"}:
        return None, f"Protocolo de proxy não suportado: '{parsed.scheme}'. Use http, https, socks4 ou socks5."
    if not parsed.hostname or not parsed.port:
        return None, "Proxy incompleto: informe host e porta."

    proxy_dict: dict[str, str] = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"}
    if parsed.username is not None:
        proxy_dict["username"] = parsed.username
    if parsed.password is not None:
        proxy_dict["password"] = parsed.password
    return proxy_dict, None


def resolve_os_spoof(os_spoof: str) -> str:
    """
    Resolve o SO do fingerprint para uma string única válida.
    Evita o bug do lambda ao passar lista para generate_fingerprint no Camoufox 0.5.9.
    """
    if os_spoof in {"windows", "macos", "linux"}:
        return os_spoof
    return random.choice(["windows", "macos", "linux"])


def build_camoufox_options(cfg: BrowserLaunchConfig) -> tuple[dict[str, Any], str | None]:
    """Monta os parâmetros validados para Camoufox(**options)."""
    os_option = resolve_os_spoof(cfg.os_spoof)

    prefs: dict[str, Any] = {
        "dom.disable_open_during_load": False,
        "privacy.trackingprotection.enabled": True,
        "privacy.trackingprotection.socialtracking.enabled": True,
        "privacy.donottrackheader.enabled": True,
        "browser.send_pings": False,
    }
    if not cfg.geoip:
        prefs["geo.enabled"] = False
    if cfg.block_webrtc:
        prefs["media.peerconnection.enabled"] = False
    if cfg.extra_prefs:
        prefs.update(cfg.extra_prefs)

    options: dict[str, Any] = {
        "headless": False,
        "os": os_option,
        "block_webrtc": bool(cfg.block_webrtc),
        "canvas_noise": bool(cfg.canvas_noise),
        "humanize": bool(cfg.humanize),
        "disable_coop": bool(cfg.disable_coop),
        "geoip": bool(cfg.geoip),
        "firefox_user_prefs": prefs,
    }

    if cfg.locale and cfg.locale != "auto" and not cfg.geoip:
        options["locale"] = cfg.locale

    if cfg.use_proxy:
        proxy_dict, err = parse_proxy_string(cfg.proxy_raw)
        if err:
            return {}, err
        options["proxy"] = proxy_dict

    if cfg.session_mode == "perfil":
        profile_dir = resolve_profile_dir(cfg.profile_name)
        options["persistent_context"] = True
        options["user_data_dir"] = str(profile_dir)
    else:
        options["persistent_context"] = False

    return options, None


def resolve_camoufox_executable() -> str | None:
    """Resolve o executável ativo (suporta camoufox.exe e camoucat.exe)."""
    try:
        from camoufox.multiversion import get_active_path

        active = get_active_path()
        if not active or not active.exists():
            return None
        for candidate in ("camoufox.exe", "camoucat.exe"):
            exe = active / candidate
            if exe.exists():
                return str(exe)
        for exe in active.glob("camou*.exe"):
            if exe.is_file():
                return str(exe)
        return None
    except Exception:
        return None


def get_installed_camoufox_info() -> tuple[str | None, str | None]:
    """Retorna (versão_completa, sha256) do binário Camoufox ativo localmente."""
    try:
        from camoufox.multiversion import get_active_path, list_installed
        from camoufox.pkgman import Version

        active = get_active_path()
        if not active or not resolve_camoufox_executable():
            return None, None
        ver = Version.from_path(active).full_string
        sha = None
        for item in list_installed():
            if item.path == active:
                sha = item.sha256
                break
        return ver, sha
    except Exception:
        return None, None


def _format_mb(num_bytes: int | float) -> str:
    return f"{num_bytes / (1024 * 1024):.0f} MB"


def check_camoufox_update_fast() -> UpdateCheckResult:
    """
    Verifica rapidamente (<1s) apenas os releases mais recentes no GitHub,
    evitando varrer dezenas de releases antigos e manifests desnecessários.
    """
    current_ver, current_sha = get_installed_camoufox_info()
    try:
        from camoufox.multiversion import get_repo_name, remove_incompatible_data
        from camoufox.pkgman import (
            GITHUB_TOKEN,
            AvailableVersion,
            RepoConfig,
            Version,
            interface_supported,
            release_interface,
        )

        remove_incompatible_data()
        repo_cfg = RepoConfig.get_default()
        pattern = repo_cfg.build_pattern()
        headers = {"Accept": "application/vnd.github+json"}
        if GITHUB_TOKEN:
            headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

        selected = None
        selected_repo = repo_cfg.repos[0]
        for repo in repo_cfg.repos:
            resp = requests.get(
                f"https://api.github.com/repos/{repo}/releases",
                params={"per_page": 6},
                headers=headers,
                timeout=8,
            )
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            releases = resp.json()

            for release in releases:
                if release.get("draft"):
                    continue
                for asset in release.get("assets", []):
                    match = pattern.match(asset.get("name", ""))
                    if not match:
                        continue
                    version = Version(build=match["build"], version=match["version"])
                    is_pre = bool(release.get("prerelease")) or version.is_alpha
                    if not repo_cfg.is_version_supported(version, is_pre):
                        continue
                    interface = release_interface(release)
                    if not interface_supported(interface):
                        continue
                    digest = asset.get("digest") or ""
                    sha256 = digest.split(":", 1)[1] if digest.startswith("sha256:") else None
                    selected = AvailableVersion(
                        version=version,
                        url=asset["browser_download_url"],
                        is_prerelease=is_pre,
                        asset_id=asset.get("id"),
                        asset_size=asset.get("size"),
                        asset_updated_at=asset.get("updated_at"),
                        sha256=sha256,
                        asset_created_at=asset.get("created_at"),
                        interface=interface,
                    )
                    selected_repo = repo
                    break
                if selected is not None:
                    break
            if selected is not None:
                break

        if selected is None:
            if current_ver:
                return UpdateCheckResult(
                    ok=True,
                    needs_install=False,
                    update_available=False,
                    current_version=current_ver,
                    latest_version=current_ver,
                    asset_size=None,
                    message=f"Camoufox v{current_ver} instalado e pronto.",
                )
            return UpdateCheckResult(
                ok=False,
                needs_install=True,
                update_available=False,
                current_version=None,
                latest_version=None,
                asset_size=None,
                message="Nenhuma versão compatível encontrada no GitHub.",
            )

        latest_ver = selected.version.full_string
        needs_install = current_ver is None
        update_available = (
            current_ver is None
            or current_ver != latest_ver
            or (bool(selected.sha256) and bool(current_sha) and selected.sha256 != current_sha)
        )
        repo_name = get_repo_name(selected_repo)
        size_txt = f" ({_format_mb(selected.asset_size)})" if selected.asset_size else ""

        if needs_install:
            msg = f"Camoufox v{latest_ver}{size_txt} pronto para baixar."
        elif update_available:
            msg = f"Nova versão disponível: v{latest_ver}{size_txt} (atual: v{current_ver})."
        else:
            msg = f"Camoufox v{current_ver} atualizado."

        return UpdateCheckResult(
            ok=True,
            needs_install=needs_install,
            update_available=update_available,
            current_version=current_ver,
            latest_version=latest_ver,
            asset_size=selected.asset_size,
            message=msg,
            candidate=selected,
            repo_config=repo_cfg,
            repo_name=repo_name,
        )
    except Exception as exc:
        if current_ver:
            return UpdateCheckResult(
                ok=True,
                needs_install=False,
                update_available=False,
                current_version=current_ver,
                latest_version=None,
                asset_size=None,
                message=f"Camoufox v{current_ver} pronto (verificação offline: {exc}).",
            )
        return UpdateCheckResult(
            ok=False,
            needs_install=True,
            update_available=False,
            current_version=None,
            latest_version=None,
            asset_size=None,
            message=f"Não foi possível verificar o Camoufox: {exc}",
        )


def install_camoufox_release(
    check_res: UpdateCheckResult,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    ensure_geoip_db: bool = False,
) -> tuple[bool, str]:
    """
    Baixa e extrai o Camoufox via streaming com progresso real em %, MB e MB/s.
    """
    import orjson
    from camoufox.browser_pin import load_pin, matches
    from camoufox.fpgen_model import ensure_fpgen_model
    from camoufox.multiversion import (
        BROWSERS_DIR,
        COMPAT_FLAG,
        load_config as load_mv_config,
        save_config as save_mv_config,
        set_active,
        version_folder_name,
    )

    def _emit(pct: int, text: str) -> None:
        if progress_cb:
            progress_cb(pct, text)

    candidate = check_res.candidate
    if candidate is None:
        return False, "Nenhuma versão selecionada para instalação."

    ver_obj = candidate.version
    ver_str = ver_obj.full_string
    sha8 = (candidate.sha256 or "")[:8]
    repo_name = check_res.repo_name or "official"
    version_folder = version_folder_name(ver_obj.version or "", ver_obj.build, sha8)
    install_path = BROWSERS_DIR / repo_name / version_folder
    staging_path = BROWSERS_DIR / repo_name / f".staging_{version_folder}"

    tmp_zip = Path(tempfile.gettempdir()) / f"camoufox_dl_{os.getpid()}_{int(time.time())}.zip"

    try:
        _emit(0, f"Conectando ao GitHub para baixar v{ver_str}...")
        hasher = hashlib.sha256()
        downloaded = 0
        start_ts = time.monotonic()
        last_emit_ts = 0.0

        with requests.get(candidate.url, stream=True, timeout=(15, 60)) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or candidate.asset_size or 0)
            with open(tmp_zip, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=262144):
                    if cancel_event and cancel_event.is_set():
                        return False, "Download cancelado pelo usuário."
                    if not chunk:
                        continue
                    fh.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)

                    now = time.monotonic()
                    if now - last_emit_ts >= 0.15:
                        elapsed = max(0.1, now - start_ts)
                        speed = (downloaded / (1024 * 1024)) / elapsed
                        if total > 0:
                            pct = min(85, int((downloaded / total) * 85))
                            _emit(
                                pct,
                                f"Baixando Camoufox v{ver_str}: "
                                f"{_format_mb(downloaded)} / {_format_mb(total)} ({speed:.1f} MB/s)",
                            )
                        else:
                            _emit(40, f"Baixando Camoufox v{ver_str}: {_format_mb(downloaded)} ({speed:.1f} MB/s)")
                        last_emit_ts = now

        if candidate.sha256:
            _emit(86, "Verificando integridade SHA256...")
            actual_sha = hasher.hexdigest()
            if actual_sha.lower() != candidate.sha256.lower():
                return False, "Falha na verificação de integridade (SHA256 divergente)."

        if staging_path.exists():
            shutil.rmtree(staging_path, ignore_errors=True)
        staging_path.mkdir(parents=True, exist_ok=True)

        _emit(88, f"Extraindo arquivos do Camoufox v{ver_str}...")
        with zipfile.ZipFile(tmp_zip, "r") as zf:
            members = zf.infolist()
            total_members = max(1, len(members))
            for idx, member in enumerate(members, start=1):
                if cancel_event and cancel_event.is_set():
                    shutil.rmtree(staging_path, ignore_errors=True)
                    return False, "Extração cancelada pelo usuário."
                zf.extract(member, staging_path)
                if idx % 40 == 0 or idx == total_members:
                    pct = 88 + int((idx / total_members) * 10)
                    _emit(min(98, pct), f"Extraindo Camoufox v{ver_str} ({idx}/{total_members})...")

        (staging_path / "version.json").write_bytes(orjson.dumps(candidate.to_metadata()))

        if install_path.exists():
            shutil.rmtree(install_path)
        install_path.parent.mkdir(parents=True, exist_ok=True)
        staging_path.rename(install_path)

        rel_path = f"browsers/{repo_name}/{version_folder}"
        pin = load_pin()
        if pin and not matches(pin, repo_name, ver_obj.version or "", ver_obj.build):
            mv_cfg = load_mv_config()
            mv_cfg["channel"] = f"{repo_name}/{'prerelease' if candidate.is_prerelease else 'stable'}"
            mv_cfg["active_version"] = rel_path
            save_mv_config(mv_cfg)
        else:
            set_active(rel_path)
        COMPAT_FLAG.touch()

        _emit(99, "Finalizando modelo de fingerprint...")
        ensure_fpgen_model()
        if ensure_geoip_db:
            from camoufox.geolocation import ALLOW_GEOIP, download_mmdb

            if ALLOW_GEOIP:
                download_mmdb()

        _emit(100, f"Camoufox v{ver_str} instalado e pronto.")
        return True, f"Camoufox v{ver_str} instalado e pronto."
    except Exception as exc:
        if staging_path.exists():
            shutil.rmtree(staging_path, ignore_errors=True)
        return False, f"Falha ao atualizar Camoufox: {exc}"
    finally:
        if tmp_zip.exists():
            try:
                tmp_zip.unlink()
            except OSError:
                pass


def _parse_semver_tuple(tag: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", tag or "")
    return tuple(int(x) for x in nums[:3]) if nums else (0, 0, 0)


def check_app_update_fast() -> AppUpdateResult:
    """Verifica no GitHub se há uma versão mais nova do próprio Navegador Stealth."""
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json"},
            timeout=5,
        )
        if resp.status_code != 200:
            return AppUpdateResult(False, None, None, None)
        data = resp.json()
        tag = (data.get("tag_name") or "").lstrip("v")
        if not tag:
            return AppUpdateResult(False, None, None, None)
        if _parse_semver_tuple(tag) <= _parse_semver_tuple(APP_VERSION):
            return AppUpdateResult(False, tag, data.get("html_url"), None)
        setup_url = None
        for asset in data.get("assets", []):
            name = (asset.get("name") or "").lower()
            if name.endswith("setup.exe"):
                setup_url = asset.get("browser_download_url")
                break
        return AppUpdateResult(True, tag, data.get("html_url"), setup_url)
    except Exception:
        return AppUpdateResult(False, None, None, None)


def run_browser_session(
    cfg: BrowserLaunchConfig,
    status_file: Path | None = None,
) -> int:
    """
    Garante que o Camoufox esteja instalado, inicia uma sessão e mantém viva
    até o usuário fechar todas as janelas/abas.
    """
    from camoufox.sync_api import Camoufox

    def _write_status(state: str, message: str = "") -> None:
        if not status_file:
            return
        try:
            payload = {"state": state, "message": message, "pid": os.getpid()}
            status_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    current_ver, _ = get_installed_camoufox_info()
    if not current_ver:
        _write_status("updating", "Baixando Camoufox pela primeira vez...")
        check_res = check_camoufox_update_fast()
        if not check_res.candidate:
            _write_status("error", check_res.message)
            return 3
        ok, msg = install_camoufox_release(
            check_res,
            progress_cb=lambda pct, text: _write_status("updating", f"{pct}% - {text}"),
            ensure_geoip_db=cfg.geoip,
        )
        if not ok:
            _write_status("error", msg)
            return 3
    elif cfg.geoip:
        try:
            from camoufox.geolocation import ALLOW_GEOIP, download_mmdb

            if ALLOW_GEOIP:
                download_mmdb()
        except Exception:
            pass

    options, err = build_camoufox_options(cfg)
    if err:
        _write_status("error", err)
        return 2

    exec_path = resolve_camoufox_executable()
    if exec_path:
        options["executable_path"] = exec_path

    target_url = normalize_url(cfg.url)
    persistent = bool(options.get("persistent_context", False))

    try:
        with Camoufox(**options) as handle:
            if persistent:
                context = handle
                page = context.pages[0] if context.pages else context.new_page()
            else:
                browser = handle
                context = browser.new_context()
                page = context.new_page()

            _write_status("running", f"Navegador aberto (SO: {options['os']})")

            try:
                page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
            except Exception as nav_exc:
                _write_status("running", f"Aberto (aviso URL: {nav_exc})")

            while True:
                if persistent:
                    if not context.pages or all(p.is_closed() for p in context.pages):
                        break
                    ativa = next((p for p in context.pages if not p.is_closed()), None)
                    if ativa is None:
                        break
                    try:
                        ativa.wait_for_timeout(300)
                    except Exception:
                        if not context.pages or all(p.is_closed() for p in context.pages):
                            break
                else:
                    if not browser.is_connected():
                        break
                    open_pages = [p for c in browser.contexts for p in c.pages if not p.is_closed()]
                    if not open_pages:
                        break
                    try:
                        open_pages[0].wait_for_timeout(300)
                    except Exception:
                        if not browser.is_connected():
                            break
                        if not [p for c in browser.contexts for p in c.pages if not p.is_closed()]:
                            break
                    time.sleep(0.01)

        _write_status("closed", "Sessão encerrada")
        return 0
    except Exception as exc:
        _write_status("error", str(exc))
        return 1
