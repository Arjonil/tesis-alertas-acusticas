"""Pruebas locales de recepción HTTP y cálculo de indicadores con datos conocidos."""

import csv
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.request import Request, urlopen

from evaluar_ensayos import evaluar
from prototipo import Handler, Panel


class PruebaReceptor(unittest.TestCase):
    def test_recepcion_http(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as servidor:
            registro = Path(tmp) / "avisos.jsonl"
            servidor.panel = Panel(None, False, None, registro)
            hilo = Thread(target=servidor.serve_forever)
            hilo.start()
            try:
                base = f"http://127.0.0.1:{servidor.server_port}"
                datos = {
                    "nodo": "esp32-1", "zona": "zona-1", "categoria": "grito",
                    "score": 0.9, "origen_modelo": "entrenado_wav",
                }
                solicitud = Request(
                    base + "/api/alertas", data=json.dumps(datos).encode(),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urlopen(solicitud, timeout=5) as respuesta:
                    self.assertEqual(respuesta.status, 201)
                    recepcion = json.load(respuesta)["id"]
                with urlopen(base + "/api/estado", timeout=5) as respuesta:
                    mostrado = json.load(respuesta)["eventos"][0]
                persistido = json.loads(registro.read_text(encoding="utf-8"))
                self.assertEqual(mostrado, persistido)
                self.assertEqual(mostrado["id"], recepcion)
                self.assertEqual(mostrado["zona"], "zona-1")
                self.assertEqual(mostrado["categoria"], "grito")
            finally:
                servidor.shutdown()
                hilo.join()

    def test_casos_conocidos(self):
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def ensayo(indice, categoria="grito"):
            inicio = base + timedelta(minutes=indice)
            return {
                "ensayo_id": str(indice), "categoria": categoria, "nodo": "esp32-1",
                "zona": "zona-1", "inicio_utc": inicio.isoformat(),
                "fin_utc": (inicio + timedelta(seconds=45)).isoformat(),
            }

        def aviso(indice, segundos, nombre, **cambios):
            instante = base + timedelta(minutes=indice, seconds=segundos)
            return {
                "id": nombre, "categoria": "grito", "nodo": "esp32-1", "zona": "zona-1",
                "recibido": instante.isoformat(), **cambios,
            }

        filas = [ensayo(i) for i in range(1, 6)] + [ensayo(6, "fondo"), ensayo(7, "llanto")]
        avisos = [
            aviso(1, 30, "a"), aviso(1, 30, "a"), aviso(1, 38, "otra-recepcion"),
            aviso(2, 10, "b", categoria="llanto"),
            aviso(3, 5, "c", zona="zona-2"), aviso(4, 31, "d"), aviso(6, 10, "e"),
            aviso(7, 3, "f", categoria="llanto"), aviso(8, 10, "fuera"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ficha, registro = Path(tmp) / "ficha.csv", Path(tmp) / "avisos.jsonl"
            with ficha.open("w", encoding="utf-8", newline="") as archivo:
                editor = csv.DictWriter(archivo, fieldnames=list(filas[0]))
                editor.writeheader()
                editor.writerows(filas)
            registro.write_text("".join(json.dumps(a) + "\n" for a in avisos), encoding="utf-8")
            informe = evaluar(ficha, registro)
        estados = [e["resultado"] for e in informe["detalle"]]
        self.assertEqual(estados, [
            "correcto", "sin_coincidencia", "sin_coincidencia", "tardio",
            "sin_aviso", "falsa_alerta", "correcto",
        ])
        self.assertEqual(informe["detalle"][0]["latencia_s"], 30)
        self.assertEqual(informe["detalle"][0]["avisos_adicionales_compatibles"], ["otra-recepcion"])
        self.assertEqual(informe["detalle"][1]["avisos_no_coincidentes"][0]["campos"], ["categoria"])
        self.assertEqual(informe["detalle"][2]["avisos_no_coincidentes"][0]["campos"], ["zona"])
        self.assertEqual(informe["objetivos"]["grito"]["proporcion_correcta"], 1 / 5)
        self.assertEqual(informe["objetivos"]["llanto"]["proporcion_correcta"], 1)
        self.assertEqual(informe["latencia_s"]["mediana"], 30)
        self.assertAlmostEqual(informe["latencia_s"]["percentil_95"], 30.9)
        self.assertEqual(informe["fondo"], {"segundos": 45, "avisos": 1, "avisos_por_hora": 80})
        self.assertEqual(informe["lineas_repetidas"], 1)
        self.assertEqual(informe["avisos_fuera_de_ensayo"], ["fuera"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
