"""Comprueba el manifiesto v1 y recalcula la comparación YAMNet sin entrenar."""
from pathlib import Path
from collections import Counter,defaultdict
import csv
import hashlib
import json
import math

ROOT=Path(__file__).resolve().parent
LABELS=('contraste','grito','llanto')


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


def require(ok,message):
    if not ok:raise ValueError(message)


def main():
    manifest=ROOT/'cierre_oe2/corpus_desarrollo_v1.csv'
    ficha=json.loads((ROOT/'cierre_oe2/ficha_corpus_v1.json').read_text(encoding='utf-8-sig'))
    require(hashlib.sha256(manifest.read_bytes()).hexdigest()==ficha['sha256_manifiesto'],'Cambió la huella del manifiesto.')
    data=rows(manifest)
    require(len(data)==6295,'El manifiesto no tiene 6295 registros.')
    require(Counter(r['particion'] for r in data)=={'train':5040,'val':1255},'Particiones inesperadas.')
    require(Counter(r['dataset'] for r in data)=={'Nonspeech7k':6278,'FSD50K':17},'Fuentes inesperadas.')
    for split in ('train','val'):
        require(Counter(r['clase_estudio'] for r in data if r['particion']==split)==ficha['por_clase_particion'][split],f'Clases inesperadas: {split}.')
    for field in ('grupo','sha256'):
        train={r[field] for r in data if r['particion']=='train'}
        val={r[field] for r in data if r['particion']=='val'}
        require(not train&val,f'Se comparte {field} entre train y val.')
    directory=ROOT/'docs/comparacion_yamnet_con_sin_fsd'
    pred=rows(directory/'predicciones_con_sin_fsd.csv')
    summary=json.loads((directory/'resumen_con_sin_fsd.json').read_text(encoding='utf-8-sig'))
    require(len(pred)==2510,'Se esperaban 2510 predicciones.')
    groups=defaultdict(list)
    for r in pred:groups[(r['modelo'],r['fuente'])].append(r)
    require(len(groups)==4,'Se esperaban dos variantes y dos fuentes por variante.')
    for rec in summary['resultados']:
        selected=groups[(rec['modelo'],rec['validacion'])]
        require(len(selected)==rec['archivos'],'Número de predicciones inesperado.')
        require(len({r['archivo'] for r in selected})==len(selected),'Hay claves repetidas.')
        matrix=[[0]*3 for _ in LABELS]
        for r in selected:
            actual=r['etiqueta'];raw=r['prediccion_sin_filtro']
            require(actual in LABELS and raw in LABELS,'Categoría inesperada.')
            matrix[LABELS.index(actual)][LABELS.index(raw)]+=1
            scores=[float(r['score_'+c]) for c in LABELS]
            require(all(math.isfinite(v) and 0<=v<=1 for v in scores),'Scores inválidos.')
            require(abs(sum(scores)-1)<1e-5,'Los scores no suman uno.')
            require(raw==LABELS[max(range(3),key=lambda i:scores[i])],'Argmax inconsistente.')
            gated='contraste' if max(scores)<.65 or float(r['pico'])<.0005 else raw
            require(gated==r['prediccion_umbral_065'],'Decisión con umbral inconsistente.')
        correct=sum(matrix[i][i] for i in range(3))/len(selected)
        require(abs(correct-rec['exactitud_sin_filtro'])<1e-12,'Exactitud inconsistente.')
        require(matrix==rec['matriz_sin_filtro'],'Matriz inconsistente.')
        if rec['f1_macro_sin_filtro'] is not None:
            f1=[]
            for i in range(3):
                tp=matrix[i][i];fp=sum(row[i] for row in matrix)-tp;fn=sum(matrix[i])-tp
                f1.append(2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0)
            require(abs(sum(f1)/3-rec['f1_macro_sin_filtro'])<1e-12,'F1 inconsistente.')
        tp=sum(r['etiqueta']!='contraste' and r['prediccion_umbral_065']!='contraste' for r in selected)
        fp=sum(r['etiqueta']=='contraste' and r['prediccion_umbral_065']!='contraste' for r in selected)
        require(tp==rec['objetivos_con_alerta'] and fp==rec['otros_con_alerta'],'Recuento de avisos inconsistente.')
        print(f"{rec['modelo']} / {rec['validacion']}: métricas y avisos comprobados ({len(selected)} archivos).")
    print('CORRECTO: manifiesto v1, 6295 archivos y 2510 predicciones comprobados.')
    print('No se ejecutó entrenamiento, escucha ni prueba física.')


if __name__=='__main__':main()
