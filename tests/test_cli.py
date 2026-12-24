"""El arranque de verdad, en otro proceso y en modo demostración: sin modelos, sin IA y sin salir de este equipo."""

from __future__ import annotations

import signal
import socket
import subprocess
import sys
import time

import httpx


def test_ctrl_c_cierra_la_oficina_con_la_pagina_abierta(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    oficina = subprocess.Popen([sys.executable, "-m", "capataz.cli", "--puerto", str(puerto),
                                "--modelos", str(tmp_path / "no-hay.toml")],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{puerto}", trust_env=False, timeout=5) as pagina:
            for _ in range(100):
                try:
                    assert pagina.get("/api/estado").json()["modo"] == "demo"
                    break
                except httpx.ConnectError:
                    time.sleep(0.1)
            with pagina.stream("GET", "/api/eventos") as eventos:   # lo que mantiene abierto el navegador
                assert eventos.status_code == 200
                oficina.send_signal(signal.SIGINT)
                oficina.wait(timeout=6)
    finally:
        if oficina.poll() is None:
            oficina.kill()
            oficina.wait()
