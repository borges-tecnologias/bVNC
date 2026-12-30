#!/usr/bin/env python3
"""
Agente do Ubuntu: compartilha a tela e aceita controle remoto.

  - Gera e guarda uma ID exclusiva (9 dígitos) e uma senha.
  - Escuta conexões diretas na porta 22118 (LAN ou IP público com porta aberta).
  - Responde à descoberta na rede local (UDP 22119).
  - Mantém conexão com o servidor de ID (22116): registra ID + IPs e aceita
    pedidos de relay (modo repetidor) quando a conexão direta não é possível.

Uso:
  python3 agent.py --server meu.servidor.com
  python3 agent.py --show            # mostra ID e senha
  python3 agent.py --new-password    # gera nova senha
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import socket
import string
import struct
import sys
from pathlib import Path

if sys.platform == "win32":
    from winscreen import ScreenSession, PortalError
else:
    from portal import ScreenSession, PortalError

VERSION = "0.3.0"  # única fonte da versão no Ubuntu/Windows: o build-dist.sh lê daqui
T_JSON = 1
T_BIN = 2
MAX_LEN = 1024 * 1024
DIRECT_PORT = 22118
DISCOVERY_PORT = 22119
DISCOVERY_MAGIC = b"VNCP?"
MAX_INFLIGHT = 2  # quadros enviados sem confirmação (controle de fluxo)

if sys.platform == "win32":
    CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "vncponte"
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "vncponte"
CONFIG_FILE = CONFIG_DIR / "config.json"

log = logging.getLogger("agent")


# ---------------------------------------------------------------- config
def gen_password():
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))


def gen_id():
    return str(secrets.randbelow(900_000_000) + 100_000_000)


def load_config():
    cfg = {}
    if CONFIG_FILE.exists():
        cfg = json.loads(CONFIG_FILE.read_text())
    changed = False
    for key, factory in (("id", gen_id), ("password", gen_password),
                         ("key", lambda: secrets.token_hex(32)),
                         ("name", socket.gethostname)):
        if key not in cfg:
            cfg[key] = factory()
            changed = True
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    if sys.platform != "win32":  # no Windows, %APPDATA% já é só do usuário
        CONFIG_FILE.chmod(0o600)


def update_config(cfg, **changes):
    """Grava só os campos indicados. A janela e o agente escrevem no mesmo arquivo:
    regravar a cópia inteira de um apagaria o que o outro mudou."""
    cfg.update(load_config())
    cfg.update(changes)
    save_config(cfg)


def lan_ips():
    ips = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # não envia nada; só escolhe a interface
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


# ---------------------------------------------------------------- framing
async def read_msg(reader):
    typ, length = struct.unpack(">BI", await reader.readexactly(5))
    if length > MAX_LEN:
        raise ValueError("mensagem grande demais")
    data = await reader.readexactly(length)
    return (typ, json.loads(data.decode())) if typ == T_JSON else (typ, data)


def send_json(writer, obj):
    data = json.dumps(obj).encode()
    writer.write(struct.pack(">BI", T_JSON, len(data)) + data)


def send_bin(writer, data):
    writer.write(struct.pack(">BI", T_BIN, len(data)) + data)


# ---------------------------------------------------------------- agente
class Agent:
    def __init__(self, cfg, screen, server=None):
        self.cfg = cfg
        self.screen = screen
        self.server = server
        self.viewers = 0
        self.fail_count = 0

    # ---- sessão de visualização (igual para conexão direta e via relay)
    async def handle_viewer(self, reader, writer, via):
        peer = writer.get_extra_info("peername")
        authed = False
        try:
            nonce = secrets.token_hex(16)
            send_json(writer, {"t": "challenge", "nonce": nonce, "id": self.cfg["id"]})
            await writer.drain()
            typ, msg = await asyncio.wait_for(read_msg(reader), 30)
            expected = hmac.new(self.cfg["password"].encode(), nonce.encode(), hashlib.sha256).hexdigest()
            if typ != T_JSON or not hmac.compare_digest(str(msg.get("mac", "")), expected):
                self.fail_count += 1
                log.warning("senha errada de %s (%s)", peer, via)
                await asyncio.sleep(min(2 * self.fail_count, 30))  # freia força bruta
                send_json(writer, {"t": "denied"})
                await writer.drain()
                return
            self.fail_count = 0
            authed = True
            self.viewers += 1
            log.info("visualizador conectado: %s via %s", peer, via)
            send_json(writer, {"t": "hello", "w": self.screen.width, "h": self.screen.height,
                               "name": self.cfg["name"], "id": self.cfg["id"]})
            await writer.drain()

            state = {"inflight": 0, "ack": asyncio.Event()}
            sender = asyncio.create_task(self._send_frames(writer, state))
            try:
                await self._receive_input(reader, state)
            finally:
                sender.cancel()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError, ValueError) as e:
            log.debug("visualizador %s saiu: %s", peer, e)
        finally:
            if authed:
                self.viewers -= 1
                log.info("visualizador desconectado: %s", peer)
            writer.close()

    async def _send_frames(self, writer, state):
        seq = 0
        loop = asyncio.get_running_loop()
        while True:
            while state["inflight"] >= MAX_INFLIGHT:
                state["ack"].clear()
                await state["ack"].wait()
            got = await loop.run_in_executor(None, self.screen.wait_frame, seq, 1.0)
            if got is None:
                continue
            seq, jpeg = got
            send_bin(writer, jpeg)
            state["inflight"] += 1
            await writer.drain()

    async def _receive_input(self, reader, state):
        s = self.screen
        while True:
            typ, m = await read_msg(reader)
            if typ != T_JSON:
                continue
            t = m.get("t")
            if t == "ack":
                state["inflight"] = max(0, state["inflight"] - 1)
                state["ack"].set()
            elif t == "move":
                s.pointer_move(float(m["x"]), float(m["y"]))
            elif t == "button":
                if "x" in m:
                    s.pointer_move(float(m["x"]), float(m["y"]))
                s.pointer_button(m.get("b", "left"), bool(m.get("down")))
            elif t == "click":
                s.pointer_move(float(m["x"]), float(m["y"]))
                b = m.get("b", "left")
                for _ in range(int(m.get("n", 1))):
                    s.pointer_button(b, True)
                    s.pointer_button(b, False)
            elif t == "scroll":
                s.scroll(int(m.get("steps", 1)))
            elif t == "key":
                s.key(int(m["keysym"]), bool(m.get("down", True)))
                if "down" not in m:
                    s.key(int(m["keysym"]), False)
            elif t == "text":
                s.type_text(str(m.get("text", ""))[:1000])

    # ---- conexão direta
    async def direct_server(self, port):
        srv = await asyncio.start_server(
            lambda r, w: self.handle_viewer(r, w, "direto"), "0.0.0.0", port)
        log.info("aceitando conexões diretas na porta %d", port)
        async with srv:
            await srv.serve_forever()

    # ---- servidor de ID / repetidor
    async def server_link(self, port):
        host, _, sport = self.server.partition(":")
        sport = int(sport or 22116)
        delay = 2
        while True:
            try:
                reader, writer = await asyncio.open_connection(host, sport)
                send_json(writer, {"t": "register", "id": self.cfg["id"], "key": self.cfg["key"],
                                   "name": self.cfg["name"], "lan": lan_ips(), "port": port})
                await writer.drain()
                _, resp = await asyncio.wait_for(read_msg(reader), 10)
                if resp.get("t") == "error" and resp.get("reason") == "id_em_uso":
                    update_config(self.cfg, id=gen_id())
                    log.warning("ID já usada por outra máquina; nova ID: %s", self.cfg["id"])
                    writer.close()
                    continue
                if resp.get("t") != "registered":
                    raise ConnectionError(f"registro recusado: {resp}")
                log.info("registrado no servidor %s (IP público visto: %s)", self.server, resp.get("public_ip"))
                delay = 2
                pinger = asyncio.create_task(self._ping(writer))
                try:
                    while True:
                        _, msg = await read_msg(reader)
                        if msg.get("t") == "relay_request":
                            asyncio.create_task(self._open_relay(host, sport, msg["session"]))
                finally:
                    pinger.cancel()
            except (OSError, asyncio.IncompleteReadError, asyncio.TimeoutError, ValueError) as e:
                log.warning("sem conexão com o servidor (%s); tentando de novo em %ds", e, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _ping(self, writer):
        while True:
            await asyncio.sleep(20)
            send_json(writer, {"t": "ping"})
            await writer.drain()

    async def _open_relay(self, host, port, session):
        try:
            reader, writer = await asyncio.open_connection(host, port)
            send_json(writer, {"t": "relay_accept", "session": session})
            await writer.drain()
            await self.handle_viewer(reader, writer, "repetidor")
        except OSError as e:
            log.warning("falha ao abrir relay: %s", e)


# ---------------------------------------------------------------- descoberta LAN
class Discovery(asyncio.DatagramProtocol):
    def __init__(self, cfg, port):
        self.cfg, self.port = cfg, port

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data.startswith(DISCOVERY_MAGIC):
            reply = {"t": "here", "id": self.cfg["id"], "name": self.cfg["name"], "port": self.port}
            self.transport.sendto(json.dumps(reply).encode(), addr)


# ---------------------------------------------------------------- main
async def run(args, cfg):
    screen = ScreenSession(cfg.get("restore_token"), args.max_width, args.fps, args.quality)
    loop = asyncio.get_running_loop()
    closed = asyncio.Event()
    screen.on_closed = lambda: loop.call_soon_threadsafe(closed.set)

    print("Aguardando permissão de compartilhamento de tela (veja o diálogo do GNOME)...")
    try:
        await loop.run_in_executor(None, screen.start)
    except PortalError as e:
        sys.exit(f"Não foi possível compartilhar a tela: {e}")
    if screen.restore_token and screen.restore_token != cfg.get("restore_token"):
        update_config(cfg, restore_token=screen.restore_token)

    print_identity(cfg)
    agent = Agent(cfg, screen, args.server)
    await loop.create_datagram_endpoint(
        lambda: Discovery(cfg, args.port), local_addr=("0.0.0.0", DISCOVERY_PORT),
        allow_broadcast=True)
    tasks = [asyncio.create_task(agent.direct_server(args.port))]
    if args.server:
        tasks.append(asyncio.create_task(agent.server_link(args.port)))
    else:
        log.info("sem --server: apenas rede local / IP direto")
    # Termina se o usuário encerrar o compartilhamento OU se uma tarefa morrer (ex.: porta em uso).
    closed_task = asyncio.create_task(closed.wait())
    done, _ = await asyncio.wait([closed_task, *tasks], return_when=asyncio.FIRST_COMPLETED)
    screen.stop()
    for t in tasks + [closed_task]:
        t.cancel()
    for t in done:
        if t is not closed_task and t.exception():
            sys.exit(f"Erro: {t.exception()}")


def print_identity(cfg):
    i = cfg["id"]
    print(f"\n  ID:    {i[:3]} {i[3:6]} {i[6:]}\n  Senha: {cfg['password']}\n  IPs:   {', '.join(lan_ips()) or '?'}\n")


def main():
    ap = argparse.ArgumentParser(description="Agente de acesso remoto (Ubuntu/Wayland)")
    ap.add_argument("--server", help="servidor de ID, ex.: meu.vps.com ou 1.2.3.4:22116")
    ap.add_argument("--port", type=int, default=DIRECT_PORT)
    ap.add_argument("--max-width", type=int, default=1920, help="largura máxima do vídeo")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--quality", type=int, default=70, help="qualidade JPEG 1-100")
    ap.add_argument("--show", action="store_true", help="mostra ID e senha e sai")
    ap.add_argument("--new-password", action="store_true")
    ap.add_argument("--set-password")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    cfg = load_config()
    if args.new_password or args.set_password:
        cfg["password"] = args.set_password or gen_password()
        save_config(cfg)
    if args.show or args.new_password or args.set_password:
        print_identity(cfg)
        return
    try:
        asyncio.run(run(args, cfg))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
