"""Procesamiento de audio y modelo compacto compartido con el nodo ESP32-S3."""

from collections import defaultdict
from contextlib import nullcontext
import csv
import io
import json
import math
from pathlib import Path
import unicodedata
from zipfile import BadZipFile, ZipFile

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.preprocessing import StandardScaler

RATE = 16_000
FRAME = 512
BANDS = (1, 3, 5, 8, 12, 17, 23, 32, 45, 61, 82, 109, 145, 193, 257)
FEATURES = 2 * (len(BANDS) - 1)
LABELS = ("contraste", "grito", "llanto")
MIN_PEAK = 0.0005
THRESHOLD = 0.65
HANN = np.hanning(FRAME)
PATH_FIELDS = (
    "path", "filepath", "file_path", "audio_path", "ruta", "ruta_audio", "ruta_wav",
    "ruta_absoluta", "ruta_relativa", "ruta_archivo", "wav_path", "archivo", "file", "filename",
)
LABEL_FIELDS = ("clase_propuesta", "label", "etiqueta", "clase", "class", "categoria", "category", "target")
LABEL_MAP = {
    "contraste": "contraste", "otro": "contraste", "fondo": "contraste", "background": "contraste",
    "negativo": "contraste", "negative": "contraste", "ruido": "contraste",
    "conversacion": "contraste", "risa": "contraste", "agua": "contraste",
    "grito": "grito", "gritos": "grito", "scream": "grito", "screaming": "grito",
    "shout": "grito", "llanto": "llanto", "llantos": "llanto",
    "cry": "llanto", "crying": "llanto", "sobbing": "llanto",
}


def normalized(text):
    folded = unicodedata.normalize("NFKD", text.strip().casefold())
    return "".join(c for c in folded if not unicodedata.combining(c)).replace(" ", "_")


def load_audio(source):
    rate, data = wavfile.read(source)
    if rate < 1 or len(data) == 0:
        raise ValueError("El WAV está vacío o tiene frecuencia inválida.")
    if data.dtype.kind == "u":
        half_range = (np.iinfo(data.dtype).max + 1) / 2
        samples = (data.astype(np.float64) - half_range) / half_range
    elif data.dtype.kind == "i":
        samples = data.astype(np.float64) / -float(np.iinfo(data.dtype).min)
    elif data.dtype.kind == "f":
        samples = data.astype(np.float64)
    else:
        raise ValueError(f"Formato WAV no compatible: {data.dtype}")
    if samples.ndim == 2:
        samples = samples.mean(axis=1)
    if not np.isfinite(samples).all():
        raise ValueError("El WAV contiene valores de audio inválidos.")
    if rate != RATE:
        divisor = math.gcd(rate, RATE)
        samples = resample_poly(samples, RATE // divisor, rate // divisor)
    return np.clip(samples, -1.0, 1.0)


def windows(samples):
    for start in range(0, len(samples), RATE):
        part = samples[start:start + RATE]
        if len(part) < RATE:
            part = np.pad(part, (0, RATE - len(part)))
        yield part


def features(samples):
    frames = samples[:(RATE // FRAME) * FRAME].reshape(-1, FRAME)
    power = abs(np.fft.rfft(frames * HANN, axis=1)) ** 2
    energies = np.stack([power[:, lo:hi].sum(axis=1) for lo, hi in zip(BANDS, BANDS[1:])], axis=1)
    relative = np.log((energies + 1e-12) / (energies.sum(axis=1, keepdims=True) + 1e-12))
    return np.r_[relative.mean(axis=0), relative.std(axis=0)]


def resolve_field(headers, requested, aliases):
    available = {normalized(field): field for field in headers if field is not None}
    for name in (normalized(requested),) if requested else aliases:
        if name in available:
            return available[name]
    raise ValueError(f"No se identificó una columna entre {', '.join(headers)}. Indícala explícitamente.")


def index_archive(archive):
    by_name = defaultdict(list)
    for member in archive.infolist():
        if member.filename.lower().endswith(".wav"):
            name = member.filename.replace('\\', "/").casefold()
            by_name[name].append(member)
            if "/" in name:
                by_name[name.rsplit("/", 1)[-1]].append(member)
    return by_name


def read_manifest(path, audio_root, path_column, label_column, label_map,
                  group_column=None, archive_index=None):
    result = []
    seen = set()
    groups = set()
    hashes = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        prefix = stream.read(8192)
        stream.seek(0)
        try:
            dialect = csv.Sniffer().sniff(prefix, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(stream, dialect=dialect)
        if not reader.fieldnames:
            raise ValueError(f"{path}: CSV vacío.")
        file_key = resolve_field(reader.fieldnames, path_column, PATH_FIELDS)
        label_key = resolve_field(reader.fieldnames, label_column, LABEL_FIELDS)
        group_key = resolve_field(reader.fieldnames, group_column, ()) if group_column else None
        if not group_key and "grupo_procedencia" in reader.fieldnames:
            group_key = "grupo_procedencia"
        for row in reader:
            location = f"{path.name}, línea {reader.line_num}"
            audio = (row.get(file_key) or "").strip()
            label = normalized(row.get(label_key) or "")
            if not audio or label not in label_map:
                raise ValueError(f"{location}: revisa la ruta y la etiqueta {row.get(label_key)!r}.")
            if archive_index is None:
                wav = Path(audio)
                if not wav.is_absolute():
                    wav = (audio_root or path.parent) / wav
                wav = wav.resolve()
                if not wav.is_file() or wav.suffix.lower() != ".wav":
                    raise ValueError(f"{location}: no se encontró el WAV {wav}.")
            else:
                key = audio.replace('\\', "/").casefold()
                matches = archive_index.get(key) or archive_index.get(key.rsplit("/", 1)[-1], [])
                if len(matches) != 1:
                    raise ValueError(f"{location}: debe haber exactamente un WAV {audio} en el ZIP.")
                wav = matches[0].filename
            if wav in seen:
                raise ValueError(f"{location}: WAV duplicado en el CSV: {wav}.")
            seen.add(wav)
            result.append((wav, label_map[label]))
            if row.get("sha256_archivo"):
                hashes.add(row["sha256_archivo"].strip().casefold())
            if group_key:
                group = (row.get(group_key) or "").strip()
                if not group:
                    raise ValueError(f"{location}: falta el grupo de procedencia.")
                groups.add(group)
    if {label for _, label in result} != set(LABELS):
        raise ValueError(f"{path.name}: se necesitan archivos de las tres clases {', '.join(LABELS)}.")
    return result, seen, groups, hashes


def extract_manifest(items, name, archive):
    inputs = []
    peaks = []
    for index, (path, label) in enumerate(items, start=1):
        try:
            samples = load_audio(io.BytesIO(archive.read(path)) if archive else path)
            # Una ventana por clip conserva el peso de cada archivo en el entrenamiento.
            selected = max(windows(samples), key=lambda part: np.dot(part, part))
            inputs.append(features(selected))
            peaks.append(np.max(np.abs(selected)))
        except (OSError, ValueError, BadZipFile) as exc:
            raise ValueError(f"No se pudo procesar {path}: {exc}") from exc
        if index % 250 == 0 or index == len(items):
            print(f"{name}: {index}/{len(items)}", flush=True)
    return np.asarray(inputs), [label for _, label in items], peaks


def fit(inputs, labels, origin):
    scaler = StandardScaler().fit(inputs)
    clf = LogisticRegression(class_weight="balanced", max_iter=600)
    clf.fit(scaler.transform(inputs), labels)
    if tuple(clf.classes_) != LABELS:
        raise ValueError("El modelo requiere las tres clases.")
    # Se incorpora la normalización en la capa lineal que ejecuta el ESP32-S3.
    weights = clf.coef_ / scaler.scale_
    bias = clf.intercept_ - weights @ scaler.mean_
    return {"version": 1, "origin": origin, "weights": weights.tolist(), "bias": bias.tolist()}


def scores(model, inputs):
    logits = np.asarray(inputs) @ np.asarray(model["weights"]).T + model["bias"]
    exp = np.exp(logits - np.max(logits, axis=-1, keepdims=True))
    return exp / exp.sum(axis=-1, keepdims=True)


def classify(model, samples, threshold):
    if np.max(np.abs(samples)) < MIN_PEAK:
        return "contraste", None
    values = scores(model, features(samples))
    best = int(np.argmax(values))
    if values[best] < threshold:
        return "contraste", None
    return LABELS[best], float(values[best])


def load_model(path):
    model = json.loads(path.read_text(encoding="utf-8"))
    if (model["version"] != 1 or model["origin"] not in {"sintetico", "entrenado_wav"}
            or np.shape(model["weights"]) != (len(LABELS), FEATURES)
            or np.shape(model["bias"]) != (len(LABELS),)
            or not np.isfinite(model["weights"]).all() or not np.isfinite(model["bias"]).all()):
        raise ValueError("El modelo no es compatible con este prototipo.")
    return model


def write_header(model, path):
    def numbers(values):
        # Notación científica válida en C incluso para cero y enteros.
        return ", ".join(f"{value:.9e}f" for value in values)

    weights = ",\n".join(f"    {{{numbers(row)}}}" for row in model["weights"])
    content = (
        "#pragma once\n#include \"acustica.h\"\n\n"
        f'#define MODEL_ORIGIN "{model["origin"]}"\n'
        f"static const float MODEL_WEIGHTS[AC_CLASSES][AC_FEATURES] = {{\n{weights}\n}};\n"
        f"static const float MODEL_BIAS[AC_CLASSES] = {{{numbers(model['bias'])}}};\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def train(args, firmware_path):
    label_map = LABEL_MAP.copy()
    for alias in args.label_map:
        key, separator, label = alias.partition("=")
        if not separator or label not in LABELS:
            raise ValueError("Usa --label-map ETIQUETA=contraste, grito o llanto.")
        label_map[normalized(key)] = label
    common = args.audio_root, args.path_col, args.label_col, label_map, args.group_col
    with ZipFile(args.audio_zip) if args.audio_zip else nullcontext() as archive:
        index = index_archive(archive) if archive else None
        training, train_paths, train_groups, train_hashes = read_manifest(args.train, *common, index)
        validation, val_paths, val_groups, val_hashes = read_manifest(args.validation, *common, index)
        if train_paths & val_paths or train_groups & val_groups or train_hashes & val_hashes:
            raise ValueError("Entrenamiento y validación comparten WAV, grupos o huellas. Corrige las listas.")
        train_x, train_y, _ = extract_manifest(training, "Entrenamiento", archive)
        val_x, val_y, val_peaks = extract_manifest(validation, "Validación", archive)
    model = fit(train_x, train_y, "entrenado_wav")
    predicted = []
    rejected = 0
    for peak, values in zip(val_peaks, scores(model, val_x)):
        best = int(np.argmax(values))
        if peak < MIN_PEAK or values[best] < THRESHOLD:
            rejected += 1
            predicted.append("contraste")
        else:
            predicted.append(LABELS[best])
    summary = {
        "ventanas_por_clip": 1,
        "ventana_segundos": 1,
        "frecuencia_hz": RATE,
        "umbral_score": THRESHOLD,
        "clips_entrenamiento": len(train_y),
        "clips_validacion": len(val_y),
        "orden_clases_matriz": LABELS,
        "ventanas_rechazadas_por_nivel_o_score": rejected,
        "matriz_confusion": confusion_matrix(val_y, predicted, labels=LABELS).tolist(),
        "metricas_validacion": classification_report(
            val_y, predicted, labels=LABELS, output_dict=True, zero_division=0),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    model_path = args.output / "modelo.json"
    model_path.write_text(json.dumps(model, indent=2), encoding="utf-8")
    (args.output / "validacion.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_header(model, firmware_path)
    print(f"Modelo: {model_path}\nValidación: {args.output / 'validacion.json'}\nFirmware: {firmware_path}")
    print(classification_report(val_y, predicted, labels=LABELS, zero_division=0))


def fixture(label, rng):
    """Señales artificiales separables para comprobar el flujo de software."""
    t = np.arange(RATE) / RATE
    frequency = {"contraste": 140, "llanto": 620, "grito": 1970}[label]
    frequency *= rng.uniform(0.87, 1.13)
    signal = np.sin(2 * np.pi * frequency * t)
    envelope = 0.6 + 0.3 * np.sin(2 * np.pi * rng.uniform(2, 8) * t)
    return 0.22 * signal * envelope + 0.011 * rng.standard_normal(RATE)


def fixture_model():
    rng = np.random.default_rng(2026)
    targets = [label for label in LABELS for _ in range(12)]
    inputs = np.array([features(fixture(label, rng)) for label in targets])
    return fit(inputs, targets, "sintetico")


def wav_bytes_to_windows(data):
    return windows(load_audio(io.BytesIO(data)))

