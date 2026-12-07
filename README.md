# PSIB2026Q2-TPI-Grupo08-Frate_Tenca_Weizman

Trabajo práctico de procesamiento de imágenes biomédicas (ITBA, 16.63, 2026 segundo cuatrimestre).
Segmentación de vasos en imágenes de fondo de ojo de la High-Resolution Fundus Image Database, combinando mapas de características de color.

Integrantes: Augusto Frate, Karolina Tenca, Leah Weizman.

## Entrega final

- [Informe final en PDF](entrega/PSIB2026Q2-FINAL-Frate%20Tenca%20Weizman.pdf)
- [Proyecto LaTeX](entrega/informe-latex/) con `main.tex` y figuras. Se compila con XeLaTeX.
- [Cuaderno de la prueba final](notebooks/99b_prueba_final.ipynb) con las salidas de la corrida.
- [Resultados y entorno de la corrida](entrega/resultados/) y [plan de evaluación](docs/plan_final.md).
- [Diferencias apareadas e intervalos de confianza](entrega/resultados/diferencias_apareadas.csv) y [versiones y semilla de la corrida](entrega/resultados/corrida.json).

El Random Forest con wavelets (E) obtuvo AUC **0,9756**, MCC **0,7537** y **47,24 %** de sensibilidad de línea central en vasos finos. Se comparó con B′, C y las dos versiones anteriores en las mismas 15 imágenes de prueba de HRF. El [tag `congelado-final`](https://github.com/afrateitba/PSIB2026Q2-TPI-Grupo08-Frate-Tenca-Weizman/tree/congelado-final) identifica el commit exacto usado para correr la evaluación. El cuaderno de arriba incluye las salidas ya calculadas.

## Instalación

Con Python 3.12:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # en Linux o macOS: .venv/bin/python
```

Para los modelos con wavelets, instalá además las versiones usadas en la corrida:

```bash
python -m pip install scikit-learn==1.9.1
python -m pip install --no-deps --use-pep517 dtcwt==0.14.0
```

En Windows conviene clonar el repositorio en una carpeta de ruta corta (por ejemplo `C:\tp`): Jupyter instala archivos con rutas muy largas y la instalación falla si la ruta completa pasa los 260 caracteres (salvo que estén habilitadas las rutas largas de Windows).

## Datos

```bash
.venv/Scripts/python scripts/download_data.py
```

Descarga la base (unos 76 megabytes) a `data/raw/`, que no se versiona. Base de Budai et al. (2013), licencia Creative Commons 4.0 con atribución. Si la descarga se corta, se vuelve a correr el mismo comando: verifica el tamaño del archivo y lo baja de nuevo.

## Segmentar una foto nueva

Los modelos reciben la foto a color y detectan automáticamente el campo de visión. Con el entorno ya activado:

```bash
python scripts/segmentar.py foto.jpg mascara.png --final E  # Random Forest + wavelets
python scripts/segmentar.py foto.jpg mascara.png --final B  # Regresión logística L1 + wavelets (B′)
```

### Versión 1 del TPI

La versión original se identifica con el tag `congelado-test`.

```bash
.venv/Scripts/python scripts/segmentar.py foto.jpg mascara.png
.venv/Scripts/python scripts/segmentar.py foto.jpg mascara.png --superpuesta vista.png   # también la foto con los vasos en verde
.venv/Scripts/python scripts/segmentar.py foto.jpg mascara.png --referencia             # método clásico: solo el detector de líneas
```

La máscara se guarda en blanco (vaso) y negro (fondo), del tamaño de la foto. Tarda unos 30 segundos por foto. Desde Python: `src.pipeline.segment_final(rgb)`.

**Qué hace:** reduce la foto a la mitad, toma el canal verde y le corrige el fondo; calcula 26 mapas de realce (verde corregido, sombrero de copa, y detector de líneas, filtro adaptado, Gabor y Frangi con la mayor respuesta entre 5 escalas y en cada escala por separado); los combina con una regresión logística por píxel y marca como vaso la probabilidad mayor que el valor fijo. Los pesos y los umbrales están en `models/pesos_combinacion.json`, ajustados con las 30 imágenes de desarrollo.

**Resultado en el conjunto de prueba** (15 imágenes de 10 personas, corrido una sola vez): coeficiente de Matthews 0,729 contra 0,709 del método clásico, +0,020 (intervalo al 95 %: 0,012 a 0,028). Detalle en `notebooks/99_prueba.ipynb`.

### Versión 2 liviana (A)

```bash
.venv/Scripts/python scripts/segmentar.py foto.jpg mascara.png --v2
```

Junta lo que quedó de la ronda de mejoras para la entrega final (etapas 5g a 5o; desvío 14.11 del plan), decidido solo con desarrollo y con la regla escrita antes de correr:
- **Wiener local con el ruido estimado en cada foto** (máscara de Immerkær con la mediana): casi no toca las fotos limpias y limpia las ruidosas;
- **normalización del fondo por división** en lugar de resta, porque la iluminación es multiplicativa;
- **regresión logística con penalidad L1**, que se queda con 13 de los 26 mapas.

Pesos y umbrales en `models/pesos_v2.json` (`notebooks/05n_version2.ipynb`). **Tarda unos 13 segundos por foto** (la versión 1, unos 18).

En desarrollo (validación cruzada por personas) da Matthews 0,748 contra 0,730 de la versión 1, y es mucho más robusta al ruido (con ruido de desvío 10, 0,72). Es una estimación optimista: varias rondas se decidieron con las mismas 30 imágenes. La comparación de las dos versiones y los modelos nuevos en prueba está en `99b_prueba_final.ipynb`. Se probaron y no quedaron: histéresis, mapas contra lesiones, relleno de exudados, B-COSFIRE, simetría de fase, aperturas por caminos y autovalores del hessiano (la apertura por reconstrucción contra lesiones, el relleno de exudados y B-COSFIRE se habían adoptado en su ronda y se sacaron por costo en `05o`: juntos tardaban 15 segundos por foto y aportaban 0,002 de Matthews).

## Ejecución

- `scripts/make_split.py`: genera `data/split.csv` (ya está generado y versionado; no se vuelve a correr).
- `notebooks/`: un cuaderno por etapa, numerado, con sus resultados guardados (se pueden leer sin volver a correrlos). Se abren con `.venv/Scripts/python -m jupyter lab`. Los cuadernos 02, 03, 04, 06 y 08 se hicieron en Colab y funcionan también localmente. `02e_color_no_lineal.ipynb` quedó armado pero no se corrió: era una prueba opcional (esquema, etapa 2e). Las máscaras de desarrollo con validación cruzada, que usan las etapas 6 a 8, las genera `05d_mascaras_desarrollo.ipynb` en `results/cache/` (no versionado); hay que correrlo antes de esas etapas.
- `notebooks/99_prueba.ipynb`: la evaluación en el conjunto de prueba. Se corrió una sola vez sobre `congelado-test` y se conserva como registro del TPI.
- `notebooks/99b_prueba_final.ipynb`: segunda evaluación sobre esa misma partición, para el trabajo final. Se ejecuta sobre `congelado-final` con HRF descargada, DT-CWT 0.14.0 y scikit-learn 1.9.1 (la versión de los Random Forest guardados). Compara E, B′, C, A y la versión 1 según `docs/plan_final.md`. El cuaderno escribe en `results/prueba_final/`. La entrega conserva una copia de los CSV de resumen, las medidas por imagen y el entorno en `entrega/resultados/`.
- `notebooks/05_segmentacion.ipynb` es la primera versión de la etapa 5, hecha en Colab: queda como registro y no se corre localmente (sus celdas reescriben archivos de `src/` y `tests/`).
- Pruebas: `.venv/Scripts/python -m pytest`

## Documentos

- `docs/esquema_v1.md`: plan del trabajo, etapas y criterios.
- `docs/plan_evaluacion.md`: cómo se evaluó el TPI original.
- `docs/plan_final.md`: protocolo y decisiones de la extensión final.

## Estructura

| Carpeta | Contenido |
|---|---|
| `src/` | Funciones del algoritmo. `config.py` tiene todos los parámetros; `data.py` lee la base (con el candado que bloquea las imágenes de prueba); `split.py` arma la partición. |
| `scripts/` | Descarga de datos, partición y `segmentar.py` (el algoritmo final para fotos nuevas). |
| `notebooks/` | Un cuaderno por etapa. |
| `tests/` | Pruebas automáticas. |
| `docs/` | Esquema y plan de evaluación. |
| `data/` | `split.csv` (versionado) y `raw/` (no versionado). |
| `results/` | Mapas y salidas intermedias (no versionado). |
| `entrega/` | Informe final, fuente LaTeX y resultados de la corrida congelada. |
| `models/` | Pesos de la regresión y umbrales del algoritmo final. |
