# Alertas acústicas por zona — tesis

> **Para revisar las fuentes completas:** si las carpetas `comparacion`, `cierre_oe2`, etc. no aparecen en tu copia, están dentro de `fuentes_experimentos.zip`. Extrae ese ZIP en la misma carpeta con `Expand-Archive .\fuentes_experimentos.zip -DestinationPath . -Force` (PowerShell). Si descargaste la entrega con esas carpetas ya presentes, puedes omitir este paso. El programa base del panel también está visible como archivos individuales.

Código y evidencias de la tesis de Arturo Díaz Pretell. Incluye los experimentos documentados en noviembre y el prototipo de dos nodos verificado en diciembre de 2026.

El proyecto estudia cómo reconocer **gritos y llantos frente a otros sonidos** y comunicar avisos con su zona de origen. La detección de una vocalización no demuestra que exista una agresión. El repositorio incluye los resultados de desarrollo en computadora y las fuentes de la integración probada en banco.

## Qué funciona y qué falta

| Componente | Estado documentado |
|---|---|
| Datos de desarrollo v1 | 6.295 archivos identificados: 5.040 train y 1.255 val; manifiesto y huellas incluidos. |
| Comparación en computadora | Regresión logística, Extra Trees, SVM RBF y CatBoost; ensayo YAMNet + SVM y comparación controlada con/sin 11 fondos FSD50K terminados. |
| Nueva revisión de 30 fondos | Provisional: 23 candidatos, seis apartados y un caso retenido adicional. Ninguno incorporado a v1. |
| Panel local | Recepción HTTP de metadatos, historial, atención y comentarios desde la computadora receptora. Se conserva el panel base de noviembre para reproducir ese avance. |
| ESP32-S3 | Captura I2S, clasificador local y envío al panel comprobados con dos nodos en la prueba de banco. |
| Acceso desde varias computadoras | Diseño previsto: navegador → panel autenticado en un equipo receptor de la red. Habilitación y prueba pendientes. |

**No se implementó una LSTM.** SVM y CatBoost son clasificadores; YAMNet se utilizó como red convolucional preentrenada para extraer características. El búfer temporal de audio es memoria de trabajo, no una arquitectura de aprendizaje de memoria a corto y largo plazo.

## Prueba de banco con dos nodos ESP32-S3

El 17 de diciembre de 2026 se comprobó el envío de avisos desde los dos nodos hasta el panel local. En un tramo del registro del Nodo 2 se generaron 11 alertas de llanto. El panel confirmó 9 y los otros 2 intentos agotaron el tiempo de conexión. Estos recuentos describen esa prueba de banco.

### Receptor y panel en Windows

1. Ejecuta `Iniciar_receptor.cmd` desde la raíz. El iniciador usa Python 3.12 de 64 bits, pide el token del receptor y guarda los avisos en `resultados/`.
2. Abre `http://127.0.0.1:8000` en la computadora receptora. El panel registra avisos por zona y permite marcar su atención y añadir comentarios.
3. Conecta la computadora y los dos nodos a la misma red. Si el equipo receptor usa un firewall, permite TCP de entrada al puerto local 8000 desde las IP de los dos ESP32.

### Receptores de demostración

El repositorio incluye las fuentes de dos receptores alternativos que reciben los mismos metadatos HTTP de los ESP32. Las pruebas automatizadas comprobaron la recepción de avisos simulados de ambas zonas y su registro. La prueba de banco con los ESP32 físicos se hizo con el receptor en Python.

- **Windows x64.** El ejecutable abre el panel local desde el navegador. Al iniciarlo por primera vez se configura el token del receptor. Con la misma PC y la misma IP, los ESP32 conservan su URL actual.
- **Android.** La app recibe los avisos y muestra el panel en el celular. Configura el mismo token y usa la URL del celular como destino del ESP32. Mantén la app abierta durante la demostración.

[Fuentes, configuración y comprobaciones de ambos receptores](Fuentes_receptores_Android_Windows.zip). El archivo contiene el código y las pruebas de los dos receptores.

### Firmware

1. Abre `nodo_esp32/` en una terminal de ESP-IDF 6.1. En una copia nueva, ejecuta `idf.py set-target esp32s3`.
2. En `idf.py menuconfig` → **Nodo acústico de tesis**, configura el número de nodo y zona (1 o 2), la captura I2S y el envío Wi-Fi. Mantén el umbral de 65 % y activa **Llanto reforzado (prueba de banco)** para reproducir los ajustes de la prueba.
3. Introduce el SSID, la clave y el token del receptor. Usa `http://<IP-de-la-PC>:8000/api/alertas` como URL de destino, sustituyendo el marcador por la IP de la computadora en esa red.
4. Graba cada placa con `idf.py -p COMx flash`, usando su puerto real. Abre el monitor con `idf.py -p COMx monitor --no-reset`. Reproduce un audio de prueba y comprueba la confirmación en el monitor y la zona en el historial del panel.

El micrófono INMP441 usa SCK en GPIO 4, WS en GPIO 5 y SD en GPIO 6. El firmware clasifica localmente y transmite los metadatos de los avisos.

## Resultados comprobados

Todos los valores de esta tabla se calcularon sobre los **mismos 1.249 archivos Nonspeech7k de validación**. Los fondos FSD50K de validación se informan aparte. Los avisos aplican score ≥ 0,65 y pico ≥ 0,0005. F1 se informa sin ese filtro; por ello no equivale a la proporción de avisos.

| Modelo y entrenamiento | F1 macro | Objetivos con aviso /456 | Otros con aviso /793 |
|---|---:|---:|---:|
| SVM 172, Nonspeech | 0,8416 | 354 | 54 |
| SVM 172, Nonspeech + 11 FSD | 0,8393 | 354 | 51 |
| CatBoost 172, Nonspeech | 0,8102 | 329 | 66 |
| CatBoost 172, Nonspeech + 11 FSD | 0,8103 | 333 | 66 |
| YAMNet + SVM, Nonspeech | 0,8005 | 312 | 52 |
| YAMNet + SVM, Nonspeech + 11 FSD | 0,8040 | 314 | 54 |

En los seis fondos FSD50K separados, SVM y CatBoost emitieron un aviso equivocado y YAMNet + SVM ninguno, en ambas variantes. Seis casos no permiten estimar falsas alertas por hora. Retirar los 11 fondos no mejoró YAMNet en esta comparación. No se atribuye al proyecto el 96,21 % comunicado por otro estudio.

## Revisar el avance sin descargar audios

Se necesita Python 3.10 o superior; esta comprobación solo utiliza la biblioteca estándar:

```powershell
python .\verificar_evidencias.py
```

Comprueba la identidad del manifiesto, los recuentos, la separación de grupos y archivos idénticos, y recalcula las métricas de la comparación YAMNet con/sin FSD desde sus predicciones. No ejecuta otro entrenamiento ni certifica las etiquetas por escucha.

## Demostración del panel local

Desde la raíz del repositorio, con Python 3.12:

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r .\requirements_prototipo.txt
& .\.venv\Scripts\python.exe .\prototipo.py demo
```

Abre `http://127.0.0.1:8000` en esa misma computadora. Los botones utilizan **señales artificiales**, para mostrar el recorrido del aviso. No son una demostración de reconocimiento de gritos reales ni del micrófono. Para probar el clasificador real con un WAV, utiliza el procedimiento siguiente.

## Clasificar un WAV con el SVM real guardado

Los modelos se guardaron con las versiones exactas del experimento. Utiliza un entorno separado si el actual no coincide. Los archivos joblib incluidos son modelos del proyecto; no cargues modelos de procedencia desconocida.

```powershell
python -m venv .venv_comparacion
& .\.venv_comparacion\Scripts\python.exe -m pip install -r .\comparacion\requirements_comparacion.txt
& .\.venv_comparacion\Scripts\python.exe .\comparacion\predecir_archivo.py --modelo .\comparacion\resultados_comprobados\modelos\svm_rbf_172.joblib --wav 'C:\ruta\ejemplo.wav' --umbral 0.65
```

También admite un archivo dentro de `train.zip`, mediante `--audio-zip` y `--archivo` en lugar de `--wav`; consulta `--help`. Esta prueba utiliza una ventana de máxima energía de un segundo. Una predicción de archivo no demuestra funcionamiento continuo ni modifica el firmware.

## Datos y reproducción de experimentos

Los audios se descargan de sus autores y no se incluyen aquí:

- Nonspeech7k v1: <https://zenodo.org/records/6967442>. Guardar `train.zip` en `datos/audio_original/`. MD5: `6841287789e0cddb60174eb7bbde8d64`. Licencia del conjunto: CC BY-NC-SA 4.0.
- FSD50K: <https://zenodo.org/records/4060432>. Extraer dev audio en `datos/audio_original/FSD50K.dev_audio/`. Guardar sus ZIP de ground truth, metadata y doc en `datos/metadatos/`. Consultar la licencia de cada grabación, conservada en el manifiesto.
- Manifiesto v1: `cierre_oe2/corpus_desarrollo_v1.csv`, SHA256 `8c605ed9f6094dd920f4f37430bb70c81472fad83e61a4f32875d8bff22f931c`. Incluye origen, categoría, partición y huella de cada WAV. Los 696 Nonspeech reservados no intervienen en las comparaciones.
- Experimento inicial: `comparacion/README.md` y `DATOS_Y_REPRODUCIBILIDAD.md`. Incluye código original de ejecución, modelos, particiones, semillas, versiones, predicciones y recálculo de métricas.
- SVM/CatBoost con fondos: `comparacion_fondos/LEEME.md`.
- Extracción YAMNet: `ensayo_yamnet/LEEME.md`. Utiliza `.venv_yamnet` por separado, pesos oficiales y código fijado a una versión. No hace falta volver a extraer para consultar los resultados.
- Búsqueda de parámetros ya ejecutada: `ajuste_yamnet/`. Se conservó C=10 y gamma=scale porque ninguna alternativa evaluada cumplió todas las restricciones de avisos.
- Comparación controlada: `comparar_fsd/comparar_yamnet.py`. Reutiliza las representaciones guardadas del ensayo; las predicciones recibidas están en `docs/comparacion_yamnet_con_sin_fsd/`.

La igualdad de resultados entre plataformas no se garantiza bit a bit. Cambiar datos, categorías, particiones o parámetros constituye un experimento nuevo. Las métricas de v1 no se presentan como métricas de la ampliación provisional.

## Organización

| Carpeta o archivo | Contenido |
|---|---|
| `prototipo.py`, `acustica.py`, `panel.html` | Entrenamiento lineal original, receptor HTTP y panel base. |
| `comparacion/`, `comparacion_fondos/` | Comparaciones y modelos para computadora. |
| `ensayo_yamnet/`, `ajuste_yamnet/`, `comparar_fsd/` | Transferencia de representaciones y ensayos controlados. |
| `cierre_oe2/` | Manifiesto v1, protocolo de datos y programa de revisión; la nueva revisión permanece provisional. |
| `nodo_esp32/` | Firmware probado con ESP32-S3, micrófono I2S y ajuste de llanto reforzado. |
| `avance_receptor/`, `Iniciar_receptor.cmd` | Receptor HTTP, panel local con comentarios y herramientas para analizar las pruebas. |
| `firmware_base_sintetica/` | **Referencia histórica con pesos sintéticos**, claramente identificada. No es el modelo entrenado actual del estudiante. |
| `docs/` | Resultados, procedencia y explicación de componentes. |
| `publicar_github.py` | Publicación de esta carpeta como repositorio público nuevo, mediante una cuenta GitHub autenticada y con la opción explícita `--publicar`. |

No copies el `model_weights.h` sintético sobre el proyecto entrenado `prueba_esp32s3`. Las configuraciones Wi-Fi reales, los entornos, los audios, los archivos personales y los resultados generados se excluyen de Git.

## Autores y licencias

El código de terceros YAMNet conserva Apache 2.0 en `ensayo_yamnet/vendor_yamnet/LICENSE` y su procedencia. El código propio se publica para revisión académica sin asignarle una licencia abierta nueva. La disponibilidad pública no sustituye los permisos de reutilización del código ni las licencias de los audios. No se publican entrevistas institucionales ni información personal de seguimiento.
