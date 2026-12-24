#!/usr/bin/env python3
"""
Cliente de teste: conecta a um agente, autentica e salva um quadro em JPEG.
Implementa a mesma lógica de conexão do app Android.

  python3 test_client.py --discover
  python3 test_client.py 192.168.0.10 --password abc
  python3 test_client.py 123456789 --server 1.2.3.4 --password abc
  python3 test_client.py 123456789 --server 1.2.3.4 --password abc --force-relay
"""
import argparse
import hashlib
import hmac
import json
import socket
import struct
import sys
import time

T_JSON, T_BIN = 1, 2


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("conexão fechada")
        buf += chunk
    return buf


def read_msg(sock):
    typ, length = struct.unpack(">BI", recv_exact(sock, 5))
    data = recv_exact(sock, length)
    return (typ, json.loads(data)) if typ == T_JSON else (typ, data)


def send_json(sock, obj):
    data = json.dumps(obj).encode()
    sock.sendall(struct.pack(">BI", T_JSON, len(data)) + data)


def discover(timeout=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    s.sendto(b"VNCP?", ("255.255.255.255", 22119))
    found = []
    end = time.time() + timeout
    while time.time() < end:
        try:
            data, addr = s.recvfrom(2048)
            info = json.loads(data)
            info["ip"] = addr[0]
            found.append(info)
        except socket.timeout:
            break
    return found


def connect(target, server, force_relay):
    """Retorna (socket, modo). Mesma ordem do app: direto -> LAN -> público -> relay."""
    if not target.isdigit():
        host, _, port = target.partition(":")
        return socket.create_connection((host, int(port or 22118)), 5), "direto (IP)"
    if not server:
        sys.exit("para conectar por ID use --server")
    shost, _, sport = server.partition(":")
    saddr = (shost, int(sport or 22116))
    s = socket.create_connection(saddr, 5)
    send_json(s, {"t": "lookup", "id": target})
    _, info = read_msg(s)
    s.close()
    print("servidor respondeu:", info)
    if not info.get("found"):
        sys.exit("ID não encontrada")
    if not force_relay:
        for ip in info["lan"] + [info["public_ip"]]:
            try:
                return socket.create_connection((ip, info["port"]), 1.5), f"direto ({ip})"
            except OSError:
                pass
    s = socket.create_connection(saddr, 5)
    send_json(s, {"t": "relay", "id": target})
    _, r = read_msg(s)
    if r.get("t") != "relay_ok":
        sys.exit(f"relay falhou: {r}")
    return s, "repetidor"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?", help="ID ou IP[:porta]")
    ap.add_argument("--server")
    ap.add_argument("--password")
    ap.add_argument("--force-relay", action="store_true")
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--frames", type=int, default=5)
    ap.add_argument("--out", default="frame.jpg")
    args = ap.parse_args()

    if args.discover:
        print(json.dumps(discover(), indent=2))
        return

    sock, mode = connect(args.target, args.server, args.force_relay)
    sock.settimeout(15)
    print("conectado:", mode)
    _, ch = read_msg(sock)
    mac = hmac.new(args.password.encode(), ch["nonce"].encode(), hashlib.sha256).hexdigest()
    send_json(sock, {"t": "auth", "mac": mac})
    _, hello = read_msg(sock)
    print("resposta:", hello)
    if hello.get("t") != "hello":
        sys.exit(1)
    t0 = time.time()
    total = 0
    for i in range(args.frames):
        typ, data = read_msg(sock)
        if typ == T_BIN:
            total += len(data)
            with open(args.out, "wb") as f:
                f.write(data)
            send_json(sock, {"t": "ack"})
    dt = time.time() - t0
    print(f"{args.frames} quadros, {total/1024:.0f} KiB em {dt:.1f}s -> salvo em {args.out}")


if __name__ == "__main__":
    main()
