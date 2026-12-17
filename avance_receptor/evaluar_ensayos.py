"""Cruza los intervalos de ensayo con el registro de recepción del prototipo."""

import argparse
import csv
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median, quantiles


PLAZO = timedelta(seconds=30)
OBJETIVOS = {"grito", "llanto"}


@dataclass(frozen=True)
class Ensayo:
    id: str
    inicio: datetime
    fin: datetime
    categoria: str
    nodo: str
    zona: str


def fecha(valor):
    instante = datetime.fromisoformat(valor)
    if instante.utcoffset() is None:
        raise ValueError(f"La fecha debe incluir un desfase horario: {valor}")
    return instante.astimezone(timezone.utc)


def leer_ficha(ruta):
    ensayos = []
    ids = set()
    with ruta.open(encoding="utf-8-sig", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            ensayo = Ensayo(
                fila["ensayo_id"].strip(), fecha(fila["inicio_utc"]), fecha(fila["fin_utc"]),
                fila["categoria"].strip(), fila["nodo"].strip(), fila["zona"].strip(),
            )
            if not ensayo.id or ensayo.id in ids:
                raise ValueError("Cada ensayo requiere un identificador único.")
            if ensayo.categoria not in OBJETIVOS | {"fondo"} or ensayo.fin <= ensayo.inicio:
                raise ValueError(f"{ensayo.id}: categoría o intervalo inválido.")
            if ensayo.categoria in OBJETIVOS:
                if not ensayo.nodo or not ensayo.zona or ensayo.fin - ensayo.inicio <= PLAZO:
                    raise ValueError(f"{ensayo.id}: indica nodo y zona y observa más de 30 segundos.")
            ids.add(ensayo.id)
            ensayos.append(ensayo)
    ensayos.sort(key=lambda e: e.inicio)
    if not ensayos:
        raise ValueError("La ficha no contiene ensayos.")
    if any(antes.fin > despues.inicio for antes, despues in zip(ensayos, ensayos[1:])):
        raise ValueError("Los intervalos de la ficha no deben superponerse.")
    return ensayos


def leer_avisos(ruta):
    avisos = {}
    repetidos = 0
    with ruta.open(encoding="utf-8-sig") as archivo:
        for linea, texto in enumerate(archivo, 1):
            try:
                aviso = json.loads(texto)
                id_aviso = aviso["id"]
                if not isinstance(id_aviso, str) or not id_aviso:
                    raise ValueError("Falta el ID de recepción.")
                if aviso["categoria"] not in OBJETIVOS or not aviso["nodo"] or not aviso["zona"]:
                    raise ValueError("Categoría, nodo o zona inválidos.")
                aviso["instante"] = fecha(aviso["recibido"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"Registro de recepción, línea {linea}: {exc}") from exc
            if id_aviso in avisos:
                if aviso != avisos[id_aviso]:
                    raise ValueError(f"El ID {id_aviso} tiene dos registros diferentes.")
                repetidos += 1
            else:
                avisos[id_aviso] = aviso
    return sorted(avisos.values(), key=lambda aviso: aviso["instante"]), repetidos


def resultado(ensayo, avisos):
    detalle = {
        "ensayo_id": ensayo.id, "categoria": ensayo.categoria,
        "avisos_ids": [aviso["id"] for aviso in avisos],
    }
    if ensayo.categoria == "fondo":
        return {**detalle, "resultado": "falsa_alerta" if avisos else "sin_alerta"}
    coincidencias = []
    diferencias = []
    for aviso in avisos:
        campos = [
            campo for campo in ("categoria", "nodo", "zona")
            if aviso[campo] != getattr(ensayo, campo)
        ]
        if campos:
            diferencias.append({"id": aviso["id"], "campos": campos})
        else:
            coincidencias.append(aviso)
    detalle["avisos_no_coincidentes"] = diferencias
    if coincidencias:
        primero = coincidencias[0]
        tiempo = primero["instante"] - ensayo.inicio
        return {
            **detalle, "resultado": "correcto" if tiempo <= PLAZO else "tardio",
            "recepcion_id": primero["id"], "latencia_s": tiempo.total_seconds(),
            "avisos_adicionales_compatibles": [aviso["id"] for aviso in coincidencias[1:]],
        }
    return {
        **detalle, "resultado": "sin_aviso" if not avisos else "sin_coincidencia",
    }


def evaluar(ficha, registro):
    ensayos = leer_ficha(ficha)
    avisos, repetidos = leer_avisos(registro)
    inicio = [ensayo.inicio for ensayo in ensayos]
    asignados = defaultdict(list)
    sin_ensayo = []
    # Un mismo aviso solo puede corresponder a un intervalo [inicio, fin).
    for aviso in avisos:
        indice = bisect_right(inicio, aviso["instante"]) - 1
        if indice >= 0 and aviso["instante"] < ensayos[indice].fin:
            asignados[ensayos[indice].id].append(aviso)
        else:
            sin_ensayo.append(aviso["id"])
    detalles = [resultado(ensayo, asignados[ensayo.id]) for ensayo in ensayos]
    por_clase = {}
    for clase in sorted(OBJETIVOS):
        recuentos = Counter(d["resultado"] for d in detalles if d["categoria"] == clase)
        total = sum(recuentos.values())
        correctos = recuentos["correcto"]
        por_clase[clase] = {
            "ensayos": total, "correctos": correctos,
            "proporcion_correcta": correctos / total if total else None,
            "resultados": dict(recuentos),
        }
    segundos_fondo = sum(
        (e.fin - e.inicio).total_seconds() for e in ensayos if e.categoria == "fondo"
    )
    avisos_fondo = sum(len(asignados[e.id]) for e in ensayos if e.categoria == "fondo")
    latencias = [d["latencia_s"] for d in detalles if "latencia_s" in d]
    percentil_95 = (
        quantiles(latencias, n=100, method="inclusive")[94]
        if len(latencias) >= 2 else next(iter(latencias), None)
    )
    return {
        "plazo_s": PLAZO.total_seconds(), "objetivos": por_clase,
        "latencia_s": {
            "n": len(latencias), "mediana": median(latencias) if latencias else None,
            "percentil_95": percentil_95,
        },
        "fondo": {
            "segundos": segundos_fondo, "avisos": avisos_fondo,
            "avisos_por_hora": avisos_fondo * 3600 / segundos_fondo if segundos_fondo else None,
        },
        "lineas_repetidas": repetidos, "avisos_fuera_de_ensayo": sin_ensayo,
        "detalle": detalles,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ficha", required=True, type=Path)
    parser.add_argument("--registro", required=True, type=Path)
    parser.add_argument("--salida", type=Path, help="Ruta nueva para el informe JSON")
    args = parser.parse_args()
    try:
        informe = json.dumps(evaluar(args.ficha, args.registro), ensure_ascii=False, indent=2) + "\n"
        if args.salida:
            with args.salida.open("x", encoding="utf-8") as archivo:
                archivo.write(informe)
        else:
            print(informe, end="")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
