"""Segmenta los vasos de una foto de fondo de ojo con el algoritmo final.

Uso:  python scripts/segmentar.py foto.jpg mascara.png
      python scripts/segmentar.py foto.jpg mascara.png --superpuesta vista.png
      python scripts/segmentar.py foto.jpg mascara.png --referencia   # solo el detector de líneas
      python scripts/segmentar.py foto.jpg mascara.png --v2           # versión 2 (etapas 5g a 5m)
      python scripts/segmentar.py foto.jpg mascara.png --final E      # proyecto final: Random Forest (E)
      python scripts/segmentar.py foto.jpg mascara.png --final B      # proyecto final: regresión logística (B′)

La máscara se guarda en blanco (vaso) y negro (fondo), del mismo tamaño que la
foto. No necesita la máscara del campo de visión: la detecta sola. Los pesos
de la combinación y los umbrales se leen de models/pesos_combinacion.json (la
versión congelada y evaluada en prueba) o, con --v2, de models/pesos_v2.json; la
regla del umbral (valor fijo, etapa 8), de config.SEGMENT_THRESHOLD_RULE. Cada
archivo de pesos guarda sus mapas y su preprocesamiento. Con --final, los modelos
del proyecto final (etapa 5x) de models/modelo_final.json y
models/modelo_final_E.joblib (src/final.py).
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.final import FINAL_PATH, segment_final_model  # noqa: E402
from src.pipeline import WEIGHTS_PATH, WEIGHTS_V2_PATH, segment_final  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("foto", type=Path)
    parser.add_argument("salida", type=Path)
    parser.add_argument("--superpuesta", type=Path, help="guarda también la foto con los vasos en verde")
    parser.add_argument("--referencia", action="store_true", help="usa solo el detector de líneas")
    parser.add_argument("--pesos", type=Path, default=WEIGHTS_PATH)
    parser.add_argument("--v2", action="store_true", help="usa la versión 2 (models/pesos_v2.json)")
    parser.add_argument("--final", choices=["E", "B"],
                        help="usa un modelo del proyecto final: E (Random Forest) o B (B′, regresión logística)")
    args = parser.parse_args()
    if args.v2:
        args.pesos = WEIGHTS_V2_PATH
    if args.final and (args.v2 or args.referencia):
        sys.exit("--final no se combina con --v2 ni con --referencia.")

    rgb = np.asarray(Image.open(args.foto).convert("RGB"))
    if args.final:
        if not FINAL_PATH.exists():
            sys.exit(f"Falta {FINAL_PATH}: correr notebooks/05x_modelos_finales.ipynb.")
        mask = segment_final_model(rgb, args.final)
    else:
        if not args.pesos.exists():
            sys.exit(f"Faltan los pesos y umbrales en {args.pesos}.")
        mask = segment_final(rgb, reference=args.referencia, path=args.pesos)
    Image.fromarray(mask.astype(np.uint8) * 255).save(args.salida)
    print(f"{args.salida}: {mask.sum():,} píxeles de vaso ({mask.mean():.1%} de la foto)")
    if args.superpuesta:
        view = rgb.copy()
        view[mask] = (0.4 * view[mask] + 0.6 * np.array([0, 255, 0])).astype(np.uint8)
        Image.fromarray(view).save(args.superpuesta)