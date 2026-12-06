"""Modelos finales del proyecto final (etapa 5x): E (Random Forest) y B′ (regresión logística con L1).

Los dos usan las mismas 62 características: los 26 filtros de la versión 2
(config.SEGMENT_FEATURES) y las 36 magnitudes de la DT-CWT (6 niveles × 6
orientaciones) ordenadas de mayor a menor dentro de cada nivel, que así no
dependen de la dirección del vaso (Hill et al., 2000; notebooks/05t y 05u).
La fase no se usa: en 05t resultó casi ruido.

El ajuste repite el de cada vuelta de 05u (E) y de 05v (B′), ahora con las 30
imágenes de desarrollo: mismas muestras (las de 05s), Random Forest de
C.RF_TREES árboles con `max_features` elegido por el error fuera de la bolsa,
λ de la L1 por validación cruzada por personas con la regla de un error
estándar, y valor fijo de mayor Matthews en la muestra de entrenamiento.

También C (Random Forest con solo los 26 filtros), para compararlo con E en
prueba (plan_final.md, cambios del 6/12): es el mismo Random Forest de 05u, sin
la DT-CWT.

Archivos: models/modelo_final.json (características, preprocesamiento, valores
fijos, pesos de B′), models/modelo_final_E.joblib y models/modelo_final_C.joblib
(los Random Forest).
"""
import hashlib
import json
from pathlib import Path

import numpy as np

from .config import DTCWT_LEVELS, RF_TREES, ROOT, SEED, SEGMENT_BACKGROUND_MODE, SEGMENT_FEATURES

FINAL_PATH = ROOT / "models" / "modelo_final.json"
RF_PATH = ROOT / "models" / "modelo_final_E.joblib"
RF_C_PATH = ROOT / "models" / "modelo_final_C.joblib"
FACTOR = 2                     # resolución de los mapas: la mitad, como en 05s, 05u y 05v
FILTERS = list(SEGMENT_FEATURES)
MAGNITUDES = [f"DT-CWT {lv} o{k} magnitud" for lv in range(1, DTCWT_LEVELS + 1) for k in range(6)]
NEEDED = FILTERS + MAGNITUDES                           # mapas que hay que calcular
FEATURES = FILTERS + [f"DT-CWT {lv} orden {r}" for lv in range(1, DTCWT_LEVELS + 1) for r in range(1, 7)]
CHUNK = 200_000                                         # filas por bloque al predecir
MODELS = ("E", "B", "C")


def maps_for(model: str) -> list[str]:
    """Mapas que hay que calcular para un modelo: C usa solo los filtros; E y B′, también la DT-CWT."""
    return FILTERS if model == "C" else NEEDED


def reorder(mag: np.ndarray, levels: int = DTCWT_LEVELS) -> np.ndarray:
    """Magnitudes (filas, niveles × 6 orientaciones) ordenadas de mayor a menor dentro de cada nivel."""
    m = np.asarray(mag).reshape(len(mag), levels, 6)
    return -np.sort(-m, axis=2).reshape(len(mag), levels * 6)


def final_features(x: np.ndarray, names: list[str]) -> np.ndarray:
    """Las 62 características finales (FEATURES) a partir de una matriz con columnas `names`.

    `names` tiene que incluir NEEDED (puede tener más columnas, como las
    muestras de 05s, que guardan también la fase).
    """
    f = x[:, [names.index(n) for n in FILTERS]]
    return np.hstack([f, reorder(x[:, [names.index(n) for n in MAGNITUDES]])])


def feature_matrix(rgb: np.ndarray, background: str = SEGMENT_BACKGROUND_MODE, names: list[str] = NEEDED
                   ) -> tuple[np.ndarray, np.ndarray]:
    """Mapas `names` estandarizados, a 1/FACTOR, como matriz (píxeles, `names`); y el campo detectado."""
    from .pipeline import _families, _feature_stream, _standardized

    region, stream = _feature_stream(rgb, FACTOR, background=background, extra=_families(names),
                                     wanted=set(names))
    index = {n: j for j, n in enumerate(names)}
    x = np.empty((region.size, len(names)), dtype=np.float32)
    for name, m in stream:
        if name in index:
            x[:, index[name]] = _standardized(m, region).ravel()
    return x, region


def _logistic(x: np.ndarray, w: np.ndarray) -> np.ndarray:
    z = w[0] + x @ w[1:]
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def fit_rf(x: np.ndarray, y: np.ndarray, n_jobs: int = 2):
    """Random Forest como en 05u: max_features entre √p, √p/2 y 2√p según el error fuera de la bolsa.

    Se cambia de √p solo si otra opción baja el error al menos 5 %. Devuelve
    (modelo, max_features elegido, error fuera de la bolsa).
    """
    from sklearn.ensemble import RandomForestClassifier

    p = x.shape[1]
    m0 = max(1, int(np.sqrt(p)))
    fits = {}
    for m in sorted({m0, max(1, m0 // 2), min(p, 2 * m0)}):
        rf = RandomForestClassifier(n_estimators=RF_TREES, min_samples_leaf=1, max_features=m, oob_score=True,
                                    n_jobs=n_jobs, random_state=SEED).fit(x, y)
        fits[m] = (rf, 1 - rf.oob_score_)
    alt = min((m for m in fits if m != m0), key=lambda m: fits[m][1])
    chosen = alt if (fits[m0][1] - fits[alt][1]) / fits[m0][1] >= 0.05 else m0
    return fits[chosen][0], chosen, fits[chosen][1]


def fit_final(samples: dict[str, dict], image_ids, groups: dict, names: list[str], n_jobs: int = 2) -> dict:
    """Ajusta E y B′ con las muestras de `image_ids` (columnas `names`), como en cada vuelta de 05u y 05v.

    `groups` (imagen → grupo de personas) se usa para elegir λ de B′. Devuelve
    un diccionario con los dos modelos, sus valores fijos y el detalle del ajuste.
    """
    from .pipeline import choose_value, choose_value_scores, fit_weights_l1

    ids = list(image_ids)
    sub = {i: {"x": final_features(samples[i]["x"], names), "y": samples[i]["y"],
               "x_thr": final_features(samples[i]["x_thr"], names), "y_thr": samples[i]["y_thr"],
               "w_thr": samples[i]["w_thr"]} for i in ids}
    w, lam, _ = fit_weights_l1(sub, ids, groups)
    value_b = choose_value(sub, w, ids)
    x = np.concatenate([sub[i]["x"] for i in ids])
    y = np.concatenate([sub[i]["y"] for i in ids])
    rf, chosen, oob = fit_rf(x, y, n_jobs)
    scores = {i: rf.predict_proba(sub[i]["x_thr"])[:, 1] for i in ids}
    value_e = choose_value_scores(scores, sub, ids)
    return {"E": {"model": rf, "value": value_e, "max_features": chosen, "oob_error": oob},
            "B": {"weights": w, "value": value_b, "lambda": lam,
                  "active": int(np.count_nonzero(w[1:]))}}


def fit_c(samples: dict[str, dict], image_ids, names: list[str], n_jobs: int = 2) -> dict:
    """Ajusta C (Random Forest con solo los 26 filtros) como en cada vuelta de 05u."""
    from .pipeline import choose_value_scores

    ids = list(image_ids)
    cols = [names.index(n) for n in FILTERS]
    sub = {i: {"x": samples[i]["x"][:, cols], "y": samples[i]["y"], "x_thr": samples[i]["x_thr"][:, cols],
               "y_thr": samples[i]["y_thr"], "w_thr": samples[i]["w_thr"]} for i in ids}
    x = np.concatenate([sub[i]["x"] for i in ids])
    y = np.concatenate([sub[i]["y"] for i in ids])
    rf, chosen, oob = fit_rf(x, y, n_jobs)
    scores = {i: rf.predict_proba(sub[i]["x_thr"])[:, 1] for i in ids}
    return {"model": rf, "value": choose_value_scores(scores, sub, ids), "max_features": chosen, "oob_error": oob}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def save_final(fit: dict, note: str = "", path: Path = FINAL_PATH, rf_path: Path = RF_PATH,
               background: str = SEGMENT_BACKGROUND_MODE) -> None:
    """Guarda los dos modelos: el Random Forest en `rf_path` (joblib comprimido) y el resto en `path` (JSON)."""
    import joblib
    import sklearn

    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(fit["E"]["model"], rf_path, compress=3)
    b = fit["B"]
    data = {"features": FEATURES, "computed_maps": NEEDED, "factor": FACTOR, "dtcwt_levels": DTCWT_LEVELS,
            "background": background, "threshold_rule": "valor fijo",
            "E": {"file": rf_path.name, "sha256": _sha256(rf_path), "value": float(fit["E"]["value"]),
                  "max_features": int(fit["E"]["max_features"]), "oob_error": float(fit["E"]["oob_error"]),
                  "trees": RF_TREES, "sklearn": sklearn.__version__},
            "B": {"intercept": float(b["weights"][0]), "coefficients": [float(v) for v in b["weights"][1:]],
                  "value": float(b["value"]), "lambda": float(b["lambda"]), "active": int(b["active"])},
            "note": note}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def save_c(fit: dict, path: Path = FINAL_PATH, rf_path: Path = RF_C_PATH) -> None:
    """Agrega C (fit_c) a un modelo_final.json ya guardado, sin tocar E ni B′."""
    import joblib
    import sklearn

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    joblib.dump(fit["model"], rf_path, compress=3)
    data["C"] = {"file": Path(rf_path).name, "sha256": _sha256(rf_path), "value": float(fit["value"]),
                 "max_features": int(fit["max_features"]), "oob_error": float(fit["oob_error"]),
                 "trees": RF_TREES, "sklearn": sklearn.__version__, "features": FILTERS,
                 "note": "Solo para comparar con E en prueba (plan_final.md, 6/12); no se entrega."}
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_final(model: str = "E", path: Path = FINAL_PATH) -> dict:
    """Carga un modelo guardado: "E" (Random Forest), "B" (B′, regresión logística) o "C" (Random Forest, filtros).

    Controla que las características y los niveles guardados sean los de este
    código, y (para los Random Forest) que el archivo sea el congelado.
    """
    if model not in MODELS:
        raise ValueError(f"Modelo desconocido: {model!r} (E, B o C)")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data["features"] != FEATURES or data["computed_maps"] != NEEDED or data["dtcwt_levels"] != DTCWT_LEVELS:
        raise ValueError("Las características guardadas no son las de este código (¿cambió config?)")
    if model not in data:
        raise ValueError(f"{path} no tiene el modelo {model}: correr notebooks/05x_modelos_finales.ipynb")
    if model == "C" and data["C"]["features"] != FILTERS:
        raise ValueError("Los filtros guardados de C no son los de este código (¿cambió config?)")
    out = {"model": model, "value": data[model]["value"], "background": data["background"]}
    if model == "B":
        out["weights"] = np.array([data["B"]["intercept"], *data["B"]["coefficients"]])
        return out
    import joblib

    rf_file = Path(path).parent / data[model]["file"]
    if not rf_file.exists():
        raise FileNotFoundError(f"Falta {rf_file}: bajarlo de la versión congelada o correr "
                                "notebooks/05x_modelos_finales.ipynb")
    if _sha256(rf_file) != data[model]["sha256"]:
        raise ValueError(f"{rf_file} no es el Random Forest congelado (sha256 distinto)")
    out["rf"] = joblib.load(rf_file)
    return out


def predict_final(loaded: dict, x: np.ndarray) -> np.ndarray:
    """Probabilidad de vaso de un modelo cargado (load_final).

    `x` tiene las columnas maps_for(modelo): NEEDED para E y B′; FILTERS para C
    (con NEEDED también sirve: los filtros son sus primeras columnas).
    """
    prob = np.empty(len(x), dtype=np.float32)
    for a in range(0, len(x), CHUNK):
        block = x[a:a + CHUNK]
        if loaded["model"] == "C":
            prob[a:a + CHUNK] = loaded["rf"].predict_proba(block[:, :len(FILTERS)])[:, 1]
            continue
        f = final_features(block, NEEDED)
        prob[a:a + CHUNK] = (loaded["rf"].predict_proba(f)[:, 1] if loaded["model"] == "E"
                             else _logistic(f, loaded["weights"]))
    return prob


def segment_final_model(rgb: np.ndarray, model: str = "E", return_score: bool = False,
                        path: Path = FINAL_PATH, loaded: dict | None = None):
    """Máscara de vasos (del tamaño de la foto) con un modelo final, como se evaluó en 05u y 05v.

    La probabilidad se calcula a 1/FACTOR, se lleva al tamaño de la foto y se
    marca lo que supera el valor fijo dentro del campo detectado. `loaded`
    permite pasar un modelo ya cargado (load_final) para no leerlo de nuevo en
    cada foto.
    """
    from .enhance import upscale
    from .fov import detect_fov_robust

    loaded = loaded or load_final(model, path)
    x, region = feature_matrix(rgb, loaded["background"], maps_for(loaded["model"]))
    prob = predict_final(loaded, x).reshape(region.shape)
    auto = detect_fov_robust(rgb)
    prob = np.where(auto, upscale(prob, auto.shape), 0.0).astype(np.float32)
    mask = (prob > loaded["value"]) & auto
    return (mask, prob) if return_score else mask
