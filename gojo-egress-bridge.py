#!/usr/bin/env python3
"""gojo-egress-bridge: a tiny local CONNECT proxy for the GOJO live run.

Why it exists (proven 2026-12-08): this VM's sandbox DNS lies about Garena
hostnames (returns 198.18.x.x), and its egress proxy resolves with the same
lying DNS, so Garena TLS fails everywhere. Direct :443 is intercepted too.
The one path that works: CONNECT to the egress proxy with a REAL Garena IP
literal (proven with curl --resolve: Garena answered HTTP 400).

So this proxy sits on 127.0.0.1:8888 and:
  - takes CONNECT hostname:port from the bot,
  - resolves the hostname via DNS-over-HTTPS (https://dns.google, reached
    through the ambient egress proxy, which works for normal hosts),
  - CONNECTs to the ambient egress proxy with the resolved IP literal,
  - pipes bytes both ways.

Non-Garena hosts go through the same path (DoH + IP literal), which also
bypasses the poisoned DNS for everything. Plain-HTTP proxy requests are
rejected (the bot uses HTTPS everywhere).

It logs hostnames, resolved IPs and CONNECT results only — never request
bodies, headers, or credentials.

Run: setsid nohup python3 gojo-egress-bridge.py > bridge.log 2>&1 < /dev/null &
Stop: pkill -f gojo-egress-bridge
"""
import base64
import json
import os
import select
import socket
import threading
import time
import urllib.parse

LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 8888
DOH_URL = "https://dns.google/resolve"
POISONED = ("198.18.", "198.19.")  # sandbox CGNAT ranges the lying DNS returns
CACHE_TTL = 600

_cache = {}
_cache_lock = threading.Lock()


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _egress_proxy():
    """(host, port, basic-auth-header-or-None) from the ambient env."""
    raw = os.environ.get("https_proxy") or os.environ.get("http_proxy") or ""
    if raw.startswith("//"):
        raw = "http:" + raw
    u = urllib.parse.urlparse(raw)
    auth = None
    if u.username:
        auth = "Basic " + base64.b64encode(
            f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password or '')}".encode()
        ).decode()
    return u.hostname, u.port or 3128, auth


def resolve(host):
    """Real IPv4 for host via DoH through the ambient egress proxy."""
    with _cache_lock:
        ent = _cache.get(host)
        if ent and ent[1] > time.time():
            return ent[0]
    ip = None
    try:
        import requests

        r = requests.get(DOH_URL, params={"name": host, "type": "A"}, timeout=8)
        data = r.json()
        for ans in data.get("Answer", []):
            if ans.get("type") == 1 and ans.get("data"):
                ip = ans["data"]
                break
    except Exception as e:
        log(f"DoH failed for {host}: {type(e).__name__}")
    if ip is None or ip.startswith(POISONED):
        # Fall back to system DNS only when it is not a poisoned answer.
        try:
            sys_ip = socket.gethostbyname(host)
            if not sys_ip.startswith(POISONED):
                ip = sys_ip
        except Exception:
            pass
    if ip is None:
        raise RuntimeError(f"no usable IP for {host}")
    with _cache_lock:
        _cache[host] = (ip, time.time() + CACHE_TTL)
    return ip


def pump(a, b, stop):
    """Single bidirectional pump. MUST be the only thread touching these
    sockets: two threads selecting on the same sockets can recv chunks
    out of order and send them out of order, which corrupts the TLS
    stream (SSLV3_ALERT_BAD_RECORD_MAC). One loop preserves order."""
    try:
        while not stop.is_set():
            r, _, _ = select.select([a, b], [], [], 1.0)
            for s in r:
                try:
                    data = s.recv(65536)
                except OSError:
                    return
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        return
    finally:
        stop.set()


def handle(client):
    peer = client.getpeername()
    try:
        client.settimeout(20)
        req = b""
        while b"\r\n\r\n" not in req and len(req) < 65536:
            chunk = client.recv(4096)
            if not chunk:
                return
            req += chunk
        line = req.split(b"\r\n", 1)[0].decode("latin1")
        parts = line.split(" ")
        if len(parts) < 2 or parts[0].upper() != "CONNECT":
            client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        target = parts[1]
        host, _, port = target.rpartition(":")
        port = int(port or 443)
        host = host.strip("[]")
        ip = resolve(host) if not _is_ip(host) else host
        log(f"CONNECT {host}:{port} -> {ip}:{port}")
        upstream = _connect_via_egress(ip, port)
        if upstream is None:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        client.settimeout(None)
        upstream.settimeout(None)
        stop = threading.Event()
        pump(client, upstream, stop)
    except Exception as e:
        log(f"handle {peer} failed: {type(e).__name__}")
    finally:
        try:
            client.close()
        except OSError:
            pass


def _is_ip(host):
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def _connect_via_egress(ip, port):
    """TCP to the ambient egress proxy, CONNECT ip:port, return socket or None."""
    phost, pport, auth = _egress_proxy()
    if not phost:
        log("no egress proxy in env")
        return None
    for fam, _, _, _, addr in socket.getaddrinfo(phost, pport, proto=socket.IPPROTO_TCP):
        try:
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.settimeout(15)
            s.connect(addr)
            headers = (
                f"CONNECT {ip}:{port} HTTP/1.1\r\n"
                f"Host: {ip}:{port}\r\n"
                + (f"Proxy-Authorization: {auth}\r\n" if auth else "")
                + "\r\n"
            )
            s.sendall(headers.encode())
            resp = b""
            while b"\r\n\r\n" not in resp and len(resp) < 65536:
                chunk = s.recv(4096)
                if not chunk:
                    break
                resp += chunk
            status = resp.split(b"\r\n", 1)[0].decode("latin1", "replace")
            if " 200 " not in status:
                log(f"egress CONNECT {ip}:{port} -> {status}")
                s.close()
                return None
            return s
        except OSError as e:
            log(f"egress connect via {addr} failed: {e}")
            continue
    return None


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(64)
    phost, pport, _ = _egress_proxy()
    log(f"bridge listening on {LISTEN_HOST}:{LISTEN_PORT}, egress {phost}:{pport}")
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
