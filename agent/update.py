"""Atualização pelas Releases do GitHub, comum às janelas do Ubuntu e do Windows.

No app Android, o mesmo papel é de Updater.kt: mudou um texto ou uma regra aqui, mude lá.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

from agent import VERSION

REPO = "borges-tecnologias/bVNC"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
SUFFIX = ".exe" if sys.platform == "win32" else ".deb"


class UpdateError(RuntimeError):
    """A mensagem é para o usuário."""


def _open(url):
    return urlopen(Request(url, headers={"User-Agent": "bVNC"}), timeout=20)


def _numbers(version):
    return tuple(int(n) for n in version.split("."))


def is_newer(version, installed=VERSION):
    return _numbers(version) > _numbers(installed)


def parse_release(release, suffix=SUFFIX):
    """JSON da Release -> (versão, (url, sha256) do instalador ou None)."""
    version = release["tag_name"].removeprefix("v")
    _numbers(version)  # tag fora do formato vX.Y.Z: ValueError
    for asset in release["assets"]:
        digest = asset.get("digest") or ""
        if asset["name"].endswith(suffix) and digest.startswith("sha256:"):
            return version, (asset["browser_download_url"], digest.removeprefix("sha256:"))
    return version, None


def published_version():
    """Última Release: (versão, instalador deste sistema ou None)."""
    try:
        with _open(API) as r:
            return parse_release(json.load(r))
    except (OSError, HTTPException, ValueError, KeyError) as e:
        if getattr(e, "code", None) == 404:
            raise UpdateError("Ainda não há nenhuma versão publicada no GitHub.") from e
        raise UpdateError("Não foi possível verificar as atualizações. Confira a internet e tente de novo.") from e


def message(version, installed=VERSION):
    if version == installed:
        return f"Você está na versão {installed}, a mesma versão que está no GitHub."
    return f"Você está na versão {installed} e no GitHub está a versão {version}."


def download(installer, path):
    """Baixa para path e confere o SHA-256; se não bater, apaga e falha."""
    url, sha256 = installer
    digest = hashlib.sha256()
    try:
        with _open(url) as r, open(path, "wb") as f:
            while chunk := r.read(1 << 16):
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != sha256:
            raise UpdateError("O arquivo baixado não confere com o do GitHub. Nada foi instalado.")
    except OSError as e:
        Path(path).unlink(missing_ok=True)
        raise UpdateError(f"Não foi possível baixar a atualização: {e}") from e
    except UpdateError:
        Path(path).unlink(missing_ok=True)
        raise


def install_deb(installer):
    """Baixa e instala no Ubuntu. O sistema pede a senha de administrador."""
    with tempfile.TemporaryDirectory(prefix="bvnc-") as folder:
        deb = os.path.join(folder, "bvnc.deb")
        download(installer, deb)
        done = subprocess.run(
            ["pkexec", "apt-get", "install", "-y", "-o", "DPkg::Lock::Timeout=60", deb],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    if done.returncode in (126, 127):
        raise UpdateError("Atualização cancelada: a senha de administrador não foi confirmada.")
    if done.returncode:
        print(done.stdout, file=sys.stderr)
        last = (done.stdout.strip().splitlines() or ["erro desconhecido"])[-1]
        raise UpdateError(f"Não foi possível instalar: {last}")


def install_exe(installer, exe):
    """Baixa e troca o .exe. O Windows não deixa apagar um .exe aberto, mas deixa renomear."""
    exe = Path(exe)
    new, old = exe.with_name(exe.name + ".new"), exe.with_name(exe.name + ".old")
    download(installer, new)
    try:
        old.unlink(missing_ok=True)
        exe.rename(old)
        try:
            new.rename(exe)
        except OSError:
            old.rename(exe)
            raise
    except OSError as e:
        new.unlink(missing_ok=True)
        raise UpdateError(f"Não foi possível trocar o programa: {e}") from e


def remove_old_exe(exe):
    """Apaga a versão anterior, deixada por install_exe."""
    try:
        Path(f"{exe}.old").unlink(missing_ok=True)
    except OSError:
        pass  # ainda fechando: fica para a próxima abertura
