"""Cruza las emisiones anotadas por ambos nodos con las recepciones del servidor."""

import argparse
import json
from pathlib import Path
import re

from evaluar_ensayos import leer_avisos
from prototipo import EMISSION_ID


LINEA_EMISION = re.compile(
    r"\bEMISION (\S+) (grito|llanto) (zona-[12])\b"
)


def medir(archivos_serie, registro):
    emisiones = {}
    for ruta in archivos_serie:
        for linea in ruta.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            coincidencia = LINEA_EMISION.search(linea)
            if not coincidencia:
                continue
            identificador, categoria, zona = coincidencia.groups()
            formato = EMISSION_ID.fullmatch(identificador)
            if not formato or zona != f"zona-{formato[1]}":
                raise ValueError(f"Emisión inválida en {ruta.name}: {linea}")
            datos = (categoria, zona)
            if identificador in emisiones and emisiones[identificador] != datos:
                raise ValueError(f"Metadatos distintos para una emisión: {identificador}")
            emisiones[identificador] = datos

    recepciones, _ = leer_avisos(registro)
    recibidas = set()
    sin_cotejo = []
    discrepancias = []
    repetidas = []
    for aviso in recepciones:
        identificador = aviso.get("id_emision")
        if identificador not in emisiones:
            sin_cotejo.append(aviso["id"])
            continue
        if emisiones[identificador] != (aviso["categoria"], aviso["zona"]):
            discrepancias.append(aviso["id"])
            continue
        if identificador in recibidas:
            repetidas.append(aviso["id"])
        recibidas.add(identificador)
    cantidad = len(emisiones)
    return {
        "emitidas": cantidad,
        "entregadas": len(recibidas),
        "proporcion_entregada": len(recibidas) / cantidad if cantidad else None,
        "emisiones_sin_recepcion": sorted(emisiones.keys() - recibidas),
        "recepciones_repetidas": repetidas,
        "recepciones_sin_emision_cotejada": sin_cotejo,
        "recepciones_con_discrepancia": discrepancias,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serie", type=Path, action="append", required=True)
    parser.add_argument("--registro", type=Path, required=True)
    args = parser.parse_args()
    try:
        informe = medir(args.serie, args.registro)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Error: {error}\n")
    print(json.dumps(informe, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
