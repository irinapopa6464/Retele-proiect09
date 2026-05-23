#!/usr/bin/env python3
"""
Proiect 09 - Retea de noduri
Aplicatie distribuita cu noduri hibride client+server.

Utilizare: python node.py <fisier_config.json>
"""

import json
import socket
import subprocess
import sys
import threading
import time
from typing import Optional


# ──────────────────────────────────────────────────────── Config ──────────────

def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ─────────────────────────────────────────────────── ServiceManager ──────────

class ServiceManager:
    """Gestioneaza serviciile locale ale unui nod."""

    def __init__(self, services: list):
        self.services = {s["name"]: s for s in services}
        self.processes: dict = {}
        self.lock = threading.Lock()

    def list_services(self) -> list:
        with self.lock:
            return [{"name": n, "status": self._status(n)} for n in self.services]

    def get_status(self, name: str) -> Optional[str]:
        with self.lock:
            if name not in self.services:
                return None
            return self._status(name)

    def _status(self, name: str) -> str:
        proc = self.processes.get(name)
        if proc and proc.poll() is None:
            return "pornit"
        return "oprit"

    def start(self, name: str) -> tuple:
        with self.lock:
            if name not in self.services:
                return False, f"Serviciu necunoscut: '{name}'"
            if self._status(name) == "pornit":
                return False, f"'{name}' ruleaza deja"
            try:
                proc = subprocess.Popen(
                    self.services[name]["start"],
                    shell=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.processes[name] = proc
                return True, f"'{name}' pornit (PID {proc.pid})"
            except Exception as e:
                return False, str(e)

    def stop(self, name: str) -> tuple:
        with self.lock:
            if name not in self.services:
                return False, f"Serviciu necunoscut: '{name}'"
            if self._status(name) == "oprit":
                return False, f"'{name}' este deja oprit"
            try:
                stop_cmd = self.services[name].get("stop", "")
                if stop_cmd:
                    subprocess.run(
                        stop_cmd, shell=True, timeout=5,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                proc = self.processes.get(name)
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                return True, f"'{name}' oprit"
            except Exception as e:
                return False, str(e)


# ──────────────────────────────────────────────── Protocol helpers ────────────

def send_msg(sock: socket.socket, obj: dict):
    """Trimite un mesaj JSON terminat cu newline."""
    sock.sendall((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))


class MsgReader:
    """Citeste mesaje JSON delimitate de newline dintr-un socket."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self._buf = b""

    def read(self) -> Optional[dict]:
        while b"\n" not in self._buf:
            try:
                chunk = self.sock.recv(4096)
            except Exception:
                return None
            if not chunk:
                return None
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        try:
            return json.loads(line.decode("utf-8"))
        except json.JSONDecodeError:
            return None


# ────────────────────────────────────────────────────────── Server ────────────

class Server:
    """Server TCP concurrent — accepta conexiuni de la alte noduri."""

    def __init__(self, host: str, port: int, svc: ServiceManager, name: str):
        self.host = host
        self.port = port
        self.svc = svc
        self.name = name

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        s.listen(20)
        threading.Thread(target=self._accept_loop, args=(s,), daemon=True).start()
        print(f"[{self.name}] Server pornit pe {self.host}:{self.port}")

    def _accept_loop(self, srv_sock: socket.socket):
        while True:
            try:
                conn, addr = srv_sock.accept()
                threading.Thread(
                    target=self._handle, args=(conn, addr), daemon=True
                ).start()
            except Exception:
                break

    def _handle(self, conn: socket.socket, addr):
        reader = MsgReader(conn)
        print(f"[{self.name}] Conexiune noua: {addr[0]}:{addr[1]}")
        try:
            while True:
                msg = reader.read()
                if msg is None:
                    break
                resp = self._dispatch(msg)
                send_msg(conn, resp)
        except Exception:
            pass
        finally:
            conn.close()
            print(f"[{self.name}] Deconectat: {addr[0]}:{addr[1]}")

    def _dispatch(self, msg: dict) -> dict:
        cmd = msg.get("cmd")
        if cmd == "list_services":
            return {"type": "services_list", "services": self.svc.list_services()}
        if cmd == "status":
            name = msg.get("service", "")
            st = self.svc.get_status(name)
            if st is None:
                return {"type": "error", "message": f"Serviciu necunoscut: '{name}'"}
            return {"type": "status_result", "service": name, "status": st}
        if cmd == "start":
            ok, text = self.svc.start(msg.get("service", ""))
            return {"type": "exec_result", "success": ok, "message": text}
        if cmd == "stop":
            ok, text = self.svc.stop(msg.get("service", ""))
            return {"type": "exec_result", "success": ok, "message": text}
        return {"type": "error", "message": f"Comanda necunoscuta: {cmd}"}


# ────────────────────────────────────────────────────────── Client ────────────

class Client:
    """
    Client TCP — mentine o singura conexiune activa catre un nod din lista
    de proximitate. La pierderea conexiunii, incearca reconectarea la urmatorul.
    """

    def __init__(self, proximity: list, name: str):
        self.proximity = proximity
        self.name = name
        self._sock: Optional[socket.socket] = None
        self._reader: Optional[MsgReader] = None
        self._target: Optional[dict] = None
        self._idx = 0
        self._lock = threading.Lock()

    def try_connect(self) -> bool:
        n = len(self.proximity)
        for i in range(n):
            node = self.proximity[(self._idx + i) % n]
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(2)
                s.connect((node["host"], node["port"]))
                s.settimeout(None)
                self._sock = s
                self._reader = MsgReader(s)
                self._target = node
                self._idx = ((self._idx + i) + 1) % n
                print(f"[{self.name}] Conectat la {node['host']}:{node['port']}")
                return True
            except Exception:
                pass
        print(f"[{self.name}] Niciun nod disponibil in lista de proximitate.")
        return False

    def send(self, msg: dict) -> Optional[dict]:
        with self._lock:
            if not self._sock:
                return None
            try:
                send_msg(self._sock, msg)
                resp = self._reader.read()
                if resp is None:
                    raise ConnectionResetError("connection closed")
                return resp
            except Exception:
                self._drop()
                return None

    def _drop(self):
        old = self._target
        self._sock = None
        self._reader = None
        self._target = None
        if old:
            print(f"\n[{self.name}] Conexiune pierduta cu {old['host']}:{old['port']}")
        threading.Thread(target=self._reconnect, daemon=True).start()

    def _reconnect(self):
        while not self.try_connect():
            time.sleep(2)

    @property
    def connected(self) -> bool:
        return self._sock is not None

    @property
    def target(self) -> Optional[dict]:
        return self._target

    def close(self):
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass


# ─────────────────────────────────────────────────────────── UI ──────────────

HELP = """
Comenzi locale:
  ls                   listeaza serviciile locale
  status <svc>         starea unui serviciu local
  start <svc>          porneste un serviciu local
  stop <svc>           opreste un serviciu local

Comenzi la distanta (necesita conexiune activa):
  rls                  listeaza serviciile nodului conectat
  rstatus <svc>        starea unui serviciu la distanta
  rstart <svc>         porneste un serviciu la distanta
  rstop <svc>          opreste un serviciu la distanta

Altele:
  info                 afiseaza starea conexiunii curente
  help                 afiseaza acest mesaj
  exit / quit          iesire
"""


def _fmt_services(services: list):
    if not services:
        print("  (niciun serviciu)")
        return
    for s in services:
        marker = "[R]" if s["status"] == "pornit" else "[ ]"
        print(f"  {marker} {s['name']:<25s} {s['status']}")


def ui_loop(svc: ServiceManager, client: Client, name: str):
    print(f"\n[{name}] Nod pornit. Tastati 'help' pentru comenzi.\n")
    while True:
        try:
            raw = input(f"{name}> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not raw:
            continue

        parts = raw.split()
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else None

        # ── Comenzi locale ──────────────────────────────────────────────────
        if cmd == "ls":
            _fmt_services(svc.list_services())

        elif cmd == "status":
            if not arg:
                print("  Utilizare: status <serviciu>")
            else:
                st = svc.get_status(arg)
                if st is None:
                    print(f"  Serviciu necunoscut: {arg}")
                else:
                    print(f"  {arg}: {st}")

        elif cmd == "start":
            if not arg:
                print("  Utilizare: start <serviciu>")
            else:
                ok, msg = svc.start(arg)
                print(f"  [{'OK' if ok else 'ERR'}] {msg}")

        elif cmd == "stop":
            if not arg:
                print("  Utilizare: stop <serviciu>")
            else:
                ok, msg = svc.stop(arg)
                print(f"  [{'OK' if ok else 'ERR'}] {msg}")

        # ── Comenzi la distanta ─────────────────────────────────────────────
        elif cmd == "rls":
            if not client.connected:
                print("  Fara conexiune la distanta.")
            else:
                r = client.send({"cmd": "list_services"})
                if r is None:
                    print("  Eroare de comunicare.")
                elif r.get("type") == "services_list":
                    _fmt_services(r["services"])
                else:
                    print(f"  Eroare: {r.get('message', r)}")

        elif cmd == "rstatus":
            if not arg:
                print("  Utilizare: rstatus <serviciu>")
            elif not client.connected:
                print("  Fara conexiune la distanta.")
            else:
                r = client.send({"cmd": "status", "service": arg})
                if r is None:
                    print("  Eroare de comunicare.")
                elif r.get("type") == "status_result":
                    print(f"  {r['service']}: {r['status']}")
                else:
                    print(f"  Eroare: {r.get('message', r)}")

        elif cmd == "rstart":
            if not arg:
                print("  Utilizare: rstart <serviciu>")
            elif not client.connected:
                print("  Fara conexiune la distanta.")
            else:
                r = client.send({"cmd": "start", "service": arg})
                if r is None:
                    print("  Eroare de comunicare.")
                elif r.get("type") == "exec_result":
                    print(f"  [{'OK' if r['success'] else 'ERR'}] {r['message']}")
                else:
                    print(f"  Eroare: {r.get('message', r)}")

        elif cmd == "rstop":
            if not arg:
                print("  Utilizare: rstop <serviciu>")
            elif not client.connected:
                print("  Fara conexiune la distanta.")
            else:
                r = client.send({"cmd": "stop", "service": arg})
                if r is None:
                    print("  Eroare de comunicare.")
                elif r.get("type") == "exec_result":
                    print(f"  [{'OK' if r['success'] else 'ERR'}] {r['message']}")
                else:
                    print(f"  Eroare: {r.get('message', r)}")

        # ── Meta comenzi ────────────────────────────────────────────────────
        elif cmd == "info":
            if client.connected and client.target:
                t = client.target
                print(f"  Conectat la: {t['host']}:{t['port']}")
            else:
                print("  Nicio conexiune activa la distanta.")

        elif cmd == "help":
            print(HELP)

        elif cmd in ("exit", "quit", "q"):
            break

        else:
            print(f"  Comanda necunoscuta: '{cmd}'. Tastati 'help'.")


# ──────────────────────────────────────────────────────────── Main ────────────

def main():
    if len(sys.argv) < 2:
        print("Utilizare: python node.py <config.json>")
        sys.exit(1)

    cfg = load_config(sys.argv[1])
    name      = cfg.get("name", "Nod")
    host      = cfg.get("host", "localhost")
    port      = int(cfg["port"])
    proximity = cfg.get("proximity_list", [])
    services  = cfg.get("services", [])

    svc = ServiceManager(services)
    Server(host, port, svc, name).start()

    client = Client(proximity, name)
    if proximity:
        if not client.try_connect():
            threading.Thread(target=client._reconnect, daemon=True).start()

    try:
        ui_loop(svc, client, name)
    finally:
        client.close()
        print(f"[{name}] Nod oprit.")


if __name__ == "__main__":
    main()
