#!/usr/bin/env python3
"""
Servidor de ID + repetidor (relay).

Funções:
  1. Registro: o agente (Ubuntu) conecta, informa sua ID, e o servidor grava
     ID -> IP público, IPs da LAN, porta, nome e último contato no SQLite.
  2. Consulta: o cliente (Android) pergunta "onde está a ID X?" e recebe os IPs.
  3. Repetidor: se a conexão direta falhar (NAT), o cliente pede um relay;
     o servidor avisa o agente, que abre uma conexão de dados, e o servidor
     passa os bytes de um lado para o outro.

Protocolo: cada mensagem = [tipo:1 byte][tamanho:4 bytes big-endian][payload]
  tipo 1 = JSON (utf-8), tipo 2 = binário (JPEG).
"""
import argparse
import asyncio
import hashlib
import json
import logging
import secrets
import sqlite3
import struct
import time

T_JSON = 1
T_BIN = 2
MAX_LEN = 16 * 1024 * 1024

log = logging.getLogger("server")


# ---------------------------------------------------------------- framing
async def read_msg(reader):
    head = await reader.readexactly(5)
    typ, length = struct.unpack(">BI", head)
    if length > MAX_LEN:
        raise ValueError("mensagem grande demais")
    data = await reader.readexactly(length)
    if typ == T_JSON:
        return typ, json.loads(data.decode())
    return typ, data


def send_json(writer, obj):
    data = json.dumps(obj).encode()
    writer.write(struct.pack(">BI", T_JSON, len(data)) + data)


# ---------------------------------------------------------------- banco
class DB:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS devices (
                id         TEXT PRIMARY KEY,
                key_hash   TEXT NOT NULL,
                name       TEXT,
                public_ip  TEXT,
                lan_ips    TEXT,
                port       INTEGER,
                last_seen  REAL
            )"""
        )
        self.conn.commit()

    def register(self, dev_id, key, name, public_ip, lan_ips, port):
        """Retorna False se a ID pertence a outra máquina (chave diferente)."""
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        row = self.conn.execute(
            "SELECT key_hash FROM devices WHERE id=?", (dev_id,)
        ).fetchone()
        if row and not secrets.compare_digest(row[0], key_hash):
            return False
        self.conn.execute(
            """INSERT INTO devices (id, key_hash, name, public_ip, lan_ips, port, last_seen)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                 public_ip=excluded.public_ip, lan_ips=excluded.lan_ips,
                 port=excluded.port, last_seen=excluded.last_seen""",
            (dev_id, key_hash, name, public_ip, json.dumps(lan_ips), port, time.time()),
        )
        self.conn.commit()
        return True

    def touch(self, dev_id):
        self.conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), dev_id))
        self.conn.commit()

    def lookup(self, dev_id):
        row = self.conn.execute(
            "SELECT name, public_ip, lan_ips, port, last_seen FROM devices WHERE id=?",
            (dev_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "name": row[0],
            "public_ip": row[1],
            "lan": json.loads(row[2] or "[]"),
            "port": row[3],
            "last_seen": row[4],
        }


# ---------------------------------------------------------------- servidor
class Server:
    def __init__(self, db):
        self.db = db
        self.agents = {}          # id -> writer da conexão de controle
        self.pending = {}         # session -> Future(reader, writer) do agente

    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        try:
            typ, msg = await asyncio.wait_for(read_msg(reader), 15)
            if typ != T_JSON:
                return
            t = msg.get("t")
            if t == "register":
                await self.on_register(msg, peer, reader, writer)
            elif t == "lookup":
                await self.on_lookup(msg, writer)
            elif t == "relay":
                await self.on_relay(msg, peer, reader, writer)
            elif t == "relay_accept":
                fut = self.pending.pop(msg.get("session", ""), None)
                if fut and not fut.done():
                    writer._relay_owned = True
                    fut.set_result((reader, writer))
                    return  # a conexão agora pertence ao relay; não fechar
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError) as e:
            log.debug("conexão %s encerrada: %s", peer, e)
        finally:
            if not writer.is_closing() and not getattr(writer, "_relay_owned", False):
                writer.close()

    async def on_register(self, msg, peer, reader, writer):
        dev_id = str(msg.get("id", ""))
        if not (dev_id.isdigit() and 6 <= len(dev_id) <= 12):
            send_json(writer, {"t": "error", "reason": "id inválida"})
            return
        ok = self.db.register(
            dev_id, str(msg.get("key", "")), str(msg.get("name", ""))[:64],
            peer[0], list(msg.get("lan", []))[:8], int(msg.get("port", 22118)),
        )
        if not ok:
            send_json(writer, {"t": "error", "reason": "id_em_uso"})
            await writer.drain()
            return
        old = self.agents.get(dev_id)
        if old:
            old.close()
        self.agents[dev_id] = writer
        log.info("registrado %s (%s) público=%s lan=%s", dev_id, msg.get("name"), peer[0], msg.get("lan"))
        send_json(writer, {"t": "registered", "public_ip": peer[0]})
        await writer.drain()
        try:
            while True:
                _, m = await asyncio.wait_for(read_msg(reader), 60)
                if isinstance(m, dict) and m.get("t") == "ping":
                    self.db.touch(dev_id)
                    send_json(writer, {"t": "pong"})
                    await writer.drain()
        finally:
            if self.agents.get(dev_id) is writer:
                del self.agents[dev_id]
            log.info("desconectado %s", dev_id)

    async def on_lookup(self, msg, writer):
        dev_id = str(msg.get("id", ""))
        info = self.db.lookup(dev_id)
        if not info:
            send_json(writer, {"t": "info", "found": False})
        else:
            info.update({"t": "info", "found": True, "online": dev_id in self.agents})
            send_json(writer, info)
        await writer.drain()

    async def on_relay(self, msg, peer, c_reader, c_writer):
        dev_id = str(msg.get("id", ""))
        agent = self.agents.get(dev_id)
        if not agent:
            send_json(c_writer, {"t": "relay_fail", "reason": "offline"})
            await c_writer.drain()
            return
        session = secrets.token_hex(16)
        fut = asyncio.get_running_loop().create_future()
        self.pending[session] = fut
        send_json(agent, {"t": "relay_request", "session": session})
        await agent.drain()
        try:
            a_reader, a_writer = await asyncio.wait_for(fut, 10)
        except asyncio.TimeoutError:
            self.pending.pop(session, None)
            send_json(c_writer, {"t": "relay_fail", "reason": "timeout"})
            await c_writer.drain()
            return
        send_json(c_writer, {"t": "relay_ok"})
        await c_writer.drain()
        log.info("relay %s <-> %s iniciado", peer[0], dev_id)
        await asyncio.gather(pipe(c_reader, a_writer), pipe(a_reader, c_writer))
        log.info("relay %s <-> %s encerrado", peer[0], dev_id)


async def pipe(reader, writer):
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


async def main():
    ap = argparse.ArgumentParser(description="Servidor de ID e repetidor")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=22116)
    ap.add_argument("--db", default="devices.db")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    srv = Server(DB(args.db))
    server = await asyncio.start_server(srv.handle, args.host, args.port)
    log.info("servidor ouvindo em %s:%d (db=%s)", args.host, args.port, args.db)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
