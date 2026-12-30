"""Testes da atualização (rodam em qualquer sistema, sem internet):  python agent/test_update.py"""
import hashlib
import tempfile
from pathlib import Path

import update

assert update.is_newer("0.10.0", "0.9.9") and not update.is_newer("0.3.0", "0.3.0")
assert not update.is_newer("0.2.9", "0.3.0")
assert "a mesma versão que está no GitHub" in update.message("0.3.0", "0.3.0")
assert update.message("0.4.0", "0.3.0") == "Você está na versão 0.3.0 e no GitHub está a versão 0.4.0."

release = {"tag_name": "v0.4.0", "assets": [
    {"name": "bvnc-0.4.0.apk", "browser_download_url": "u1", "digest": "sha256:aa"},
    {"name": "bvnc_0.4.0_all.deb", "browser_download_url": "u2", "digest": "sha256:bb"},
    {"name": "bvnc-windows-0.4.0.exe", "browser_download_url": "u3", "digest": None}]}
assert update.parse_release(release, ".deb") == ("0.4.0", ("u2", "bb"))
assert update.parse_release(release, ".exe") == ("0.4.0", None)  # sem SHA-256, sem instalador
try:
    update.parse_release({"tag_name": "teste", "assets": []})
    raise SystemExit("deveria recusar a tag")
except ValueError:
    pass

with tempfile.TemporaryDirectory() as folder:
    source, exe = Path(folder, "novo"), Path(folder, "bvnc.exe")
    source.write_bytes(b"novo")
    exe.write_bytes(b"velho")
    try:
        update.install_exe((source.as_uri(), "00"), exe)
        raise SystemExit("deveria recusar o SHA-256 errado")
    except update.UpdateError:
        pass
    assert exe.read_bytes() == b"velho" and len(list(Path(folder).iterdir())) == 2
    update.install_exe((source.as_uri(), hashlib.sha256(b"novo").hexdigest()), exe)
    assert exe.read_bytes() == b"novo"
    update.remove_old_exe(exe)
    assert len(list(Path(folder).iterdir())) == 2
print("ok")
