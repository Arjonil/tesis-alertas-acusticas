"""Entrenamiento, receptor HTTP y panel local del prototipo acústico."""

import argparse
from collections import deque
from datetime import datetime, timezone
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import re
from threading import Lock
import uuid
import webbrowser
from zipfile import BadZipFile

import numpy as np

from acustica import (
    LABELS, THRESHOLD, classify, fixture, fixture_model, load_model, train, wav_bytes_to_windows,
    write_header,
)

ROOT = Path(__file__).resolve().parent
HEADER = ROOT / "firmware" / "main" / "model_weights.h"
MAX_WAV_BYTES = 20 * 1024 * 1024
ZONES = {"zona-1", "zona-2"}
EMISSION_ID = re.compile(r"([12])-[0-9a-f]{16}-[0-9a-f]{8}")


class Panel:
    def __init__(self, model, demo, token, receipt_log=None):
        self.model = model
        self.demo = demo
        self.token = token
        self.receipt_log = receipt_log
        self.events = deque(maxlen=200)
        self.lock = Lock()

    def add(self, node, zone, label, score, origin, *, from_node=False, emission_id=None):
        if (not isinstance(node, str) or not 1 <= len(node) <= 32
                or not all(c.isascii() and (c.isalnum() or c in "_-") for c in node)
                or zone not in ZONES or label not in LABELS[1:]
                or not isinstance(score, (int, float)) or not math.isfinite(score)
                or not 0 <= score <= 1 or origin not in {"sintetico", "entrenado_wav"}):
            raise ValueError("Metadatos del evento inválidos.")
        if emission_id is not None:
            match = EMISSION_ID.fullmatch(emission_id) if isinstance(emission_id, str) else None
            if not match or node != f"esp32-{match[1]}" or zone != f"zona-{match[1]}":
                raise ValueError("El ID de emisión debe corresponder al nodo y la zona.")
        event = {
            "id": uuid.uuid4().hex, "nodo": node, "zona": zone, "categoria": label,
            "score": round(score, 4), "origen_modelo": origin,
            "recibido": datetime.now(timezone.utc).isoformat(), "reconocido": None,
        }
        if emission_id is not None:
            event["id_emision"] = emission_id
        with self.lock:
            if from_node and self.receipt_log:
                with self.receipt_log.open("a", encoding="utf-8") as log:
                    log.write(json.dumps(event, ensure_ascii=False) + "\n")
            self.events.appendleft(event)
        print(f"Alerta {label} | {zone} | {node} | modelo {origin}", flush=True)
        return event["id"]

    def acknowledge(self, event_id):
        with self.lock:
            for event in self.events:
                if event["id"] == event_id:
                    if event["reconocido"] is None:
                        event["reconocido"] = datetime.now(timezone.utc).isoformat()
                    return
        raise ValueError("La alerta ya no está en la lista.")

    def state(self):
        with self.lock:
            return {
                "modo": "sintetico" if self.demo else "operativo",
                "modelo_pc": self.model["origin"] if self.model else None,
                "eventos": [dict(event) for event in self.events],
            }

    def process(self, chunks, zone, node):
        if zone not in ZONES:
            raise ValueError("Elige una zona válida.")
        alerts = 0
        count = 0
        last_alert = None
        for index, samples in enumerate(chunks):
            count += 1
            label, score = classify(self.model, samples, THRESHOLD)
            if label in LABELS[1:] and (last_alert is None or index - last_alert >= 3):
                self.add(node, zone, label, score, self.model["origin"])
                last_alert = index
                alerts += 1
        return {"ventanas": count, "alertas": alerts}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, payload, mime="application/json; charset=utf-8"):
        data = json.dumps(payload, ensure_ascii=False).encode() if isinstance(payload, dict) else payload
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def read_body(self, limit):
        size = int(self.headers.get("Content-Length", "0"))
        if not 1 <= size <= limit:
            raise ValueError(f"El cuerpo debe tener entre 1 y {limit} bytes.")
        data = self.rfile.read(size)
        if len(data) != size:
            raise ValueError("La solicitud llegó incompleta.")
        return data

    def json_body(self):
        payload = json.loads(self.read_body(4096))
        if not isinstance(payload, dict):
            raise ValueError("El cuerpo JSON debe ser un objeto.")
        return payload

    def is_local(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def is_local_origin(self):
        if not self.is_local():
            return False
        origin = self.headers.get("Origin")
        port = self.server.server_port
        return origin in {None, f"http://localhost:{port}", f"http://127.0.0.1:{port}"}

    def do_GET(self):
        if not self.is_local():
            self.reply(403, {"error": "El panel se abre en la computadora receptora."})
        elif self.path == "/":
            self.reply(200, self.server.panel_html, "text/html; charset=utf-8")
        elif self.path == "/api/estado":
            self.reply(200, self.server.panel.state())
        else:
            self.reply(404, {"error": "Ruta desconocida."})

    def do_POST(self):
        panel = self.server.panel
        if self.path == "/api/alertas":
            header = self.headers.get("Authorization", "")
            authorized = (
                hmac.compare_digest(header.encode(), f"Bearer {panel.token}".encode())
                if panel.token else self.is_local_origin()
            )
        else:
            authorized = self.is_local_origin()
        if not authorized:
            self.reply(403, {"error": "Solicitud no autorizada."})
            return
        try:
            if self.path == "/api/alertas":
                payload = self.json_body()
                event_id = panel.add(
                    payload["nodo"], payload["zona"], payload["categoria"],
                    payload["score"], payload["origen_modelo"], from_node=True,
                    emission_id=payload.get("id_emision"),
                )
                self.reply(201, {"id": event_id})
            elif self.path.startswith("/api/reconocer/"):
                panel.acknowledge(self.path.rsplit("/", 1)[-1])
                self.reply(200, {"ok": True})
            elif self.path == "/api/demo" and panel.demo:
                payload = self.json_body()
                label = payload["patron"]
                if label not in LABELS:
                    raise ValueError("Patrón de prueba desconocido.")
                samples = fixture(label, np.random.default_rng())
                self.reply(200, panel.process([samples], payload["zona"], "prueba-PC"))
            elif self.path == "/api/wav" and panel.model and not panel.demo:
                zone = self.headers.get("X-Zona", "")
                wav = self.read_body(MAX_WAV_BYTES)
                self.reply(200, panel.process(wav_bytes_to_windows(wav), zone, "archivo-PC"))
            else:
                self.reply(404, {"error": "Esta prueba no está disponible en el modo actual."})
        except (KeyError, ValueError, TypeError, OSError) as exc:
            self.reply(400, {"error": str(exc)})


def serve(args):
    demo = args.command == "demo"
    if args.host != "127.0.0.1" and not args.token:
        raise ValueError("Para recibir nodos por la red, indica --token con la misma clave del firmware.")
    model = fixture_model() if demo else load_model(args.model) if args.model else None
    if model and not demo and model["origin"] != "entrenado_wav":
        raise ValueError("Para cargar WAV se necesita un modelo entrenado. Usa demo para señales sintéticas.")
    panel_html = args.panel.read_bytes()
    if args.registro:
        args.registro.parent.mkdir(parents=True, exist_ok=True)
        with args.registro.open("a", encoding="utf-8"):
            pass
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.panel_html = panel_html
        server.panel = Panel(model, demo, args.token, args.registro)
        address = f"http://127.0.0.1:{server.server_port}"
        print(f"Panel: {address}\nDetén el servicio con Ctrl+C.", flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    training = commands.add_parser("train", help="Entrenar y exportar con dos listas CSV")
    training.add_argument("--train", type=Path, default=ROOT / "particiones" / "entrenamiento.csv")
    training.add_argument("--validation", type=Path, default=ROOT / "particiones" / "validacion.csv")
    audio = training.add_mutually_exclusive_group()
    audio.add_argument("--audio-root", type=Path, help="Carpeta con WAV sin comprimir")
    audio.add_argument("--audio-zip", type=Path, help="ZIP original que contiene los WAV")
    training.add_argument("--path-col")
    training.add_argument("--label-col")
    training.add_argument("--group-col")
    training.add_argument("--label-map", action="append", default=[], metavar="ETIQUETA=CLASE")
    training.add_argument("--output", type=Path, default=ROOT / "resultados")
    training.add_argument("--firmware-main", type=Path, default=HEADER.parent,
                          help="Carpeta main de un proyecto ESP-IDF con el detector instalado")
    commands.add_parser("export-demo", help="Exportar el modelo sintético de verificación a C")
    for name in ("demo", "serve"):
        server = commands.add_parser(name)
        server.add_argument("--host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
        server.add_argument("--port", type=int, default=8000)
        server.add_argument("--token")
        server.add_argument("--no-browser", action="store_true")
        server.add_argument("--panel", type=Path, default=ROOT / "panel.html")
        server.add_argument("--registro", type=Path, help="JSONL local de avisos recibidos por HTTP")
        server.set_defaults(model=None)
        if name == "serve":
            server.add_argument("--model", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "train":
            if not all((args.firmware_main / name).is_file() for name in ("CMakeLists.txt", "acustica.h")):
                raise ValueError(f"Primero copia el firmware del detector en {args.firmware_main}.")
            train(args, args.firmware_main / HEADER.name)
        elif args.command == "export-demo":
            write_header(fixture_model(), HEADER)
            print(f"Modelo sintético exportado: {HEADER}")
        else:
            serve(args)
    except (KeyError, TypeError, ValueError, OSError, BadZipFile) as exc:
        parser.exit(2, f"Error: {exc}\n")
    except KeyboardInterrupt:
        print("\nServicio detenido.")


if __name__ == "__main__":
    main()
