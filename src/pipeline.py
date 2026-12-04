"""Algoritmo final de segmentación, en una sola función (etapas 5b y 5e; plan, desvíos 14.5 y 14.6).

Recibe solo la foto a color, como lo hará con las imágenes de la cátedra:
1. reduce la foto a 1/SEGMENT_FACTOR y detecta el campo de visión;
2. toma el verde, con los vasos como valores altos, y le corrige el fondo
   (gaussiana de σ = SEGMENT_BACKGROUND_SIGMA_REL × diámetro);
3. calcula los filtros de la etapa 4 sobre ese verde, con la mayor respuesta
   entre escalas y además en cada escala por separado, y estandariza los
   mapas (SEGMENT_FEATURES) dentro del campo detectado;
4. los combina con una regresión logística (pesos ajustados con desarrollo);
5. agranda la probabilidad al tamaño original y aplica el umbral con la regla de
   la etapa 8 (SEGMENT_THRESHOLD_RULE: valor fijo): marca como vaso la
   probabilidad mayor que el valor guardado, dentro del campo de visión
   detectado a resolución original (segment_final).

La referencia clásica (plan, sección 10) es el mismo camino con un solo mapa,
el detector de líneas, y la misma regla de umbral.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .config import (EVAL_BG_FRACTION, ROOT, SEGMENT_BACKGROUND_MODE, SEGMENT_BACKGROUND_SIGMA_REL,
                     SEGMENT_BALANCED_TRAINING,
                     SEGMENT_BASE_FEATURES, SEGMENT_FACTOR, SEGMENT_FEATURES, SEGMENT_FRACTION,
                     SEGMENT_REFERENCE_FILTER, SEED)

WEIGHTS_PATH = ROOT / "models" / "pesos_combinacion.json"
WEIGHTS_V2_PATH = ROOT / "models" / "pesos_v2.json"   # versión 2 (etapas 5g a 5m; notebooks/05n_version2.ipynb)
N_TRAIN = 20_000    # píxeles de vaso y de fondo por imagen para ajustar los pesos
N_THR = 30_000      # píxeles de la muestra fija por imagen para elegir la fracción
FRACTIONS = np.round(np.arange(0.05, 0.20, 0.01), 2)   # fracciones candidatas


def _feature_stream(rgb: np.ndarray, factor: int, texture: bool = False,
                    background: str = SEGMENT_BACKGROUND_MODE, lesion: bool = False,
                    extra: frozenset = frozenset(), wanted=None):
    """Mapas sin estandarizar, de a uno, a 1/`factor`: (campo detectado, generador de (nombre, mapa)).

    Genera los de SEGMENT_BASE_FEATURES (los orientados como la mayor respuesta
    entre escalas, igual que apply_filter), cada filtro orientado y Frangi en
    cada escala de la etapa 4 por separado y, si `texture`, la textura de la
    matriz de coocurrencia del verde corregido. Calcula un mapa por vez y solo
    guarda el verde y las mayores respuestas, así que entra en memoria también
    a resolución completa. `background` es el modo de preprocess.preprocesar_verde;
    con `lesion`, también los mapas contra las lesiones (config.LESION_FEATURES), y
    con `extra`, las familias de config.NEW_FEATURE_FAMILIES que nombra (etapa 5l).
    Con `wanted` (nombres de mapas), solo calcula lo necesario para esos mapas:
    así los que L1 deja en cero (etapa 5m) no se calculan. Sin `wanted`, todos.
    """
    from . import config as c
    from .enhance import (apply_filter, bcosfire, fdog_edge, frangi_filter, gabor_filter, glcm_texture,
                          hessian_eigenvalues, line_detector, line_opening_reconstruction, matched_filter,
                          path_openings, phase_symmetry, prepare_maps, quantize, scale_px, sigma_for_width)
    from .preprocess import preprocesar_verde

    maps, region, d = prepare_maps(rgb, ["Verde"], factor)
    green = preprocesar_verde(maps["Verde"], region, d, background, SEGMENT_BACKGROUND_SIGMA_REL)
    del maps

    def need(name):
        return wanted is None or name in wanted

    def generate():
        yield "verde corregido", green
        if need("sombrero de copa"):
            yield "sombrero de copa", apply_filter("sombrero de copa", green, d)
        if need("Frangi"):
            yield "Frangi", apply_filter("Frangi", green, d)
        best = {}
        for w, rel in zip(c.ENHANCE_WIDTHS_PX, c.ENHANCE_WIDTHS_REL):
            px = scale_px(rel, d)
            s = max(sigma_for_width(px), c.ENHANCE_SIGMA_MIN_PX)
            makers = {"detector de líneas": lambda: line_detector(green, max(c.ENHANCE_LINE_LENGTH * px, 3)),
                      "filtro adaptado": lambda: matched_filter(green, s, c.ENHANCE_MATCHED_LENGTH * s),
                      "Gabor": lambda: gabor_filter(green, s, c.ENHANCE_GABOR_ELONGATION),
                      "Frangi": lambda: frangi_filter(green, [s])}
            for name, make in makers.items():
                want_scale, want_best = need(f"{name} {w}"), name != "Frangi" and need(name)
                if not (want_scale or want_best):
                    continue
                m = make()
                if want_scale:
                    yield f"{name} {w}", m
                if want_best:
                    best[name] = m if name not in best else np.maximum(best[name], m)
        yield from best.items()
        if lesion:
            for rel, name in zip(c.LESION_LINE_REL, c.LESION_FEATURES):
                if need(name):
                    yield name, line_opening_reconstruction(green, max(3.0, scale_px(rel, d)))
            window = int(round(scale_px(c.LESION_FDOG_WINDOW_REL, d)))
            for w, rel in zip(c.ENHANCE_WIDTHS_PX, c.ENHANCE_WIDTHS_REL):
                if need(f"borde asimétrico {w}"):
                    s = max(sigma_for_width(scale_px(rel, d)), c.ENHANCE_SIGMA_MIN_PX)
                    yield f"borde asimétrico {w}", fdog_edge(green, s, c.ENHANCE_MATCHED_LENGTH * s, window)
        if "fase" in extra:
            lams = [max(c.PHASE_WAVELENGTH_MIN_PX, 2 * scale_px(rel, d)) for rel in c.ENHANCE_WIDTHS_REL]
            total, per_scale = phase_symmetry(green, lams)
            yield c.PHASE_FEATURES[0], total
            yield from zip(c.PHASE_FEATURES[1:], per_scale)
        if "B-COSFIRE" in extra:
            k = d / c.COSFIRE_DRIVE_DIAMETER

            def scaled(p, f):
                return {"sigma": p["sigma"] * f, "rhos": [r * f for r in p["rhos"]],
                        "sigma0": p["sigma0"] * f, "alpha": p["alpha"]}
            if need(c.COSFIRE_FEATURES[0]):
                yield c.COSFIRE_FEATURES[0], bcosfire(green, **scaled(c.COSFIRE_SYMMETRIC, k))
            if need(c.COSFIRE_FEATURES[1]):
                yield c.COSFIRE_FEATURES[1], bcosfire(green, **scaled(c.COSFIRE_SYMMETRIC, k * c.COSFIRE_FINE_FACTOR))
            if need(c.COSFIRE_FEATURES[2]):
                yield c.COSFIRE_FEATURES[2], bcosfire(green, **scaled(c.COSFIRE_ASYMMETRIC, k), symmetric=False)
        if "caminos" in extra:
            lengths = [max(3.0, scale_px(r, d)) for r in c.PATH_LENGTH_REL]
            yield from zip(c.PATH_FEATURES, path_openings(green, region, lengths))
        if "hessiano" in extra:
            for w, rel in zip(c.ENHANCE_WIDTHS_PX, c.ENHANCE_WIDTHS_REL):
                if not (need(f"hessiano λ1 {w}") or need(f"hessiano λ2 {w}")):
                    continue
                l1, l2 = hessian_eigenvalues(green, max(sigma_for_width(scale_px(rel, d)), c.ENHANCE_SIGMA_MIN_PX))
                yield f"hessiano λ1 {w}", l1
                yield f"hessiano λ2 {w}", l2
        if "DT-CWT" in extra:
            from .enhance import dtcwt_maps
            every = c.DTCWT_FEATURES + c.DTCWT_TRIG_FEATURES
            names = every if wanted is None else [n for n in every if n in wanted]
            top = max(int(n.split()[1]) for n in names)
            for lv, k, mag, phase in dtcwt_maps(green, top):
                yield f"DT-CWT {lv} o{k} magnitud", mag
                yield f"DT-CWT {lv} o{k} fase", phase
                if need(f"DT-CWT {lv} o{k} coseno") or need(f"DT-CWT {lv} o{k} seno"):
                    yield f"DT-CWT {lv} o{k} coseno", np.cos(phase)
                    yield f"DT-CWT {lv} o{k} seno", np.sin(phase)
        if texture:
            window = max(3, int(round(scale_px(c.GLCM_WINDOW_REL, d))) | 1)
            for name, m in glcm_texture(quantize(green, c.GLCM_LEVELS, region), c.GLCM_LEVELS, window).items():
                yield f"textura {name}", m

    return region, generate()


def _wants_lesion(features) -> bool:
    from .config import LESION_FEATURES

    return any(n in LESION_FEATURES for n in features)


def _families(features) -> frozenset:
    """Las familias de config.NEW_FEATURE_FAMILIES (y la DT-CWT) que tienen algún mapa en `features`."""
    from .config import DTCWT_FEATURES, NEW_FEATURE_FAMILIES

    from .config import DTCWT_TRIG_FEATURES

    fams = {k for k, names in NEW_FEATURE_FAMILIES.items() if any(n in names for n in features)}
    if any(n in DTCWT_FEATURES or n in DTCWT_TRIG_FEATURES for n in features):
        fams.add("DT-CWT")
    return frozenset(fams)


def _standardized(m: np.ndarray, region: np.ndarray) -> np.ndarray:
    from .color import standardize

    return standardize(np.asarray(m, dtype=np.float32), region)


def compute_features(rgb: np.ndarray, factor: int = SEGMENT_FACTOR,
                     background: str = SEGMENT_BACKGROUND_MODE,
                     features: list[str] = SEGMENT_FEATURES) -> tuple[np.ndarray, np.ndarray]:
    """Los mapas de SEGMENT_FEATURES estandarizados, a 1/`factor` de la resolución.

    Devuelve (mapas con forma (n_mapas, alto, ancho), campo detectado a esa
    resolución). Usa solo la foto. Tiene todos los mapas en memoria: a
    resolución completa conviene feature_scores.
    """
    region, stream = _feature_stream(rgb, factor, any(n.startswith("textura") for n in features),
                                     background, _wants_lesion(features), _families(features), set(features))
    maps = {n: _standardized(m, region) for n, m in stream if n in features}
    return np.stack([maps[n] for n in features]), region


def compute_feature_bank(rgb: np.ndarray, factor: int = SEGMENT_FACTOR) -> tuple[np.ndarray, list[str]]:
    """Banco completo de mapas de las rondas de mejoras (etapas 5e, 5h y 5l), con lesiones, las
    familias nuevas y la textura.

    Devuelve (mapas estandarizados, nombres): primero SEGMENT_FEATURES, en su
    orden, y después el resto en el orden en que se calculan.
    """
    from .config import NEW_FEATURE_FAMILIES

    region, stream = _feature_stream(rgb, factor, texture=True, lesion=True,
                                     extra=frozenset(NEW_FEATURE_FAMILIES))
    maps = {n: _standardized(m, region) for n, m in stream}
    names = SEGMENT_FEATURES + [n for n in maps if n not in SEGMENT_FEATURES]
    return np.stack([maps[n] for n in names]), names


def feature_scores(rgb: np.ndarray, weight_sets: list[np.ndarray], factor: int = SEGMENT_FACTOR,
                   keep: tuple[str, ...] = (), background: str = SEGMENT_BACKGROUND_MODE,
                   features: list[str] = SEGMENT_FEATURES
                   ) -> tuple[list[np.ndarray], dict[str, np.ndarray], np.ndarray]:
    """Probabilidad de vaso para uno o varios juegos de pesos, calculando los mapas de a uno.

    Devuelve (una probabilidad por juego de pesos, a 1/`factor` y en float32;
    los mapas de `keep`, estandarizados; campo detectado). Da lo mismo que
    compute_features + predict_logistic sin tener los 26 mapas en memoria.
    """
    region, stream = _feature_stream(rgb, factor, background=background, lesion=_wants_lesion(features),
                                     extra=_families(features), wanted=set(features) | set(keep))
    index = {n: j for j, n in enumerate(features)}
    lins = [np.full(region.shape, w[0], dtype=np.float64) for w in weight_sets]
    kept = {}
    for name, m in stream:
        if name not in index:
            continue
        z = _standardized(m, region)
        for lin, w in zip(lins, weight_sets):
            lin += w[1 + index[name]] * z
        if name in keep:
            kept[name] = z
    probs = [(1.0 / (1.0 + np.exp(-np.clip(lin, -35, 35)))).astype(np.float32) for lin in lins]
    return probs, kept, region


def sample_features(image_id: str, factor: int = SEGMENT_FACTOR,
                    background: str = SEGMENT_BACKGROUND_MODE,
                    features: list[str] = SEGMENT_FEATURES) -> np.ndarray:
    """Valores de los mapas de SEGMENT_FEATURES en los píxeles de la muestra fija de una imagen de desarrollo.

    Filas: píxeles de la muestra (src/evaluation.py); columnas: mapas. Calcula
    los mapas de a uno.
    """
    from .data import load_image
    from .evaluation import load_sample, sample_values

    s = load_sample(image_id)
    region, stream = _feature_stream(load_image(image_id), factor, background=background,
                                     lesion=_wants_lesion(features), extra=_families(features),
                                     wanted=set(features))
    cols = {n: sample_values(_standardized(m, region), s).astype(np.float32)
            for n, m in stream if n in features}
    return np.stack([cols[n] for n in features], axis=1)


def _full_size(score: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    from .enhance import upscale

    return score if score.shape == tuple(shape) else upscale(score, shape)


def _threshold(score_full: np.ndarray, fov_full: np.ndarray, fraction: float | None,
               value: float | None) -> np.ndarray:
    from .segment import segmentar_fraccion

    if value is not None:
        return (score_full > value) & fov_full
    return segmentar_fraccion(score_full, fov_full, fraction)[0]


def segment_image(rgb: np.ndarray, weights: np.ndarray, fraction: float | None = SEGMENT_FRACTION,
                  value: float | None = None, features: np.ndarray | None = None,
                  return_score: bool = False, factor: int = SEGMENT_FACTOR,
                  background: str = SEGMENT_BACKGROUND_MODE, feature_names: list[str] = SEGMENT_FEATURES):
    """Máscara de vasos (booleana, del tamaño de la foto) con la combinación de filtros.

    `weights` son los de fit_weights / load_weights (ordenada al origen primero).
    El umbral marca la `fraction` más alta del campo detectado; si se da
    `value`, en cambio, marca la probabilidad mayor que `value`. `features`
    permite pasar los mapas ya calculados (compute_features) para no repetirlos.
    """
    from .fov import detect_fov_robust
    from .stats import predict_logistic

    if features is not None:
        prob = predict_logistic(features.reshape(len(features), -1).T, weights)
        prob = prob.reshape(features.shape[1:]).astype(np.float32)
    else:
        (prob,), _, _ = feature_scores(rgb, [weights], factor, background=background, features=feature_names)
    prob = _full_size(prob, rgb.shape[:2])
    mask = _threshold(prob, detect_fov_robust(rgb), fraction, value)
    return (mask, prob) if return_score else mask


def segment_reference(rgb: np.ndarray, fraction: float | None = SEGMENT_FRACTION,
                      value: float | None = None, features: np.ndarray | None = None,
                      factor: int = SEGMENT_FACTOR, background: str = SEGMENT_BACKGROUND_MODE,
                      feature_names: list[str] = SEGMENT_FEATURES) -> np.ndarray:
    """Referencia clásica: solo el detector de líneas sobre el verde, con la misma regla de umbral."""
    from .fov import detect_fov_robust

    if features is not None:
        score = features[feature_names.index(SEGMENT_REFERENCE_FILTER)]
    else:
        _, kept, _ = feature_scores(rgb, [], factor, keep=(SEGMENT_REFERENCE_FILTER,), background=background,
                                    features=[SEGMENT_REFERENCE_FILTER])
        score = kept[SEGMENT_REFERENCE_FILTER]
    return _threshold(_full_size(score, rgb.shape[:2]), detect_fov_robust(rgb), fraction, value)


def _choose(rng: np.random.Generator, idx: np.ndarray, n: int) -> np.ndarray:
    return rng.choice(idx, n, replace=len(idx) < n)


def training_pixels(image_id: str, values: np.ndarray | None = None,
                    balanced: bool = SEGMENT_BALANCED_TRAINING,
                    factor: int = SEGMENT_FACTOR,
                    background: str = SEGMENT_BACKGROUND_MODE,
                    features: list[str] = SEGMENT_FEATURES) -> dict[str, np.ndarray]:
    """Píxeles de una imagen de desarrollo para ajustar los pesos y elegir la fracción.

    Salen de la muestra fija de evaluación (src/evaluation.py), con la semilla
    que depende de la imagen, como en notebooks/05b y 05e: "x" e "y" son
    N_TRAIN píxeles de vaso y N_TRAIN de fondo (para los pesos); "x_thr",
    "y_thr" y "w_thr" son N_THR píxeles de la muestra con su peso (el fondo
    pesa 1 / EVAL_BG_FRACTION), para elegir la fracción. Con `balanced`, los
    píxeles de vaso son un tercio de cada clase de grosor (finos, medianos y
    gruesos; etapa 5f) en lugar de sorteados al azar; el fondo y la muestra
    para el umbral son los mismos. `values` son los de sample_features, si ya
    se calcularon.
    """
    from .evaluation import load_sample
    from .vessels import MEDIUM, THICK, THIN

    s = load_sample(image_id)
    v = sample_features(image_id, factor, background, features) if values is None else values
    rng = np.random.default_rng(SEED + sum(map(ord, image_id)))
    pos, neg = np.flatnonzero(s.truth), np.flatnonzero(~s.truth)
    pick_pos, pick_neg = rng.choice(pos, N_TRAIN, replace=False), rng.choice(neg, N_TRAIN, replace=False)
    thr = rng.choice(len(s.truth), N_THR, replace=False)
    if balanced:
        pick_pos = np.concatenate([_choose(rng, np.flatnonzero(s.cls == c), N_TRAIN // 3)
                                   for c in (THIN, MEDIUM, THICK)])
    pick = np.r_[pick_pos, pick_neg]
    return {"x": v[pick], "y": s.truth[pick], "x_thr": v[thr], "y_thr": s.truth[thr],
            "w_thr": np.where(s.truth[thr], 1.0, 1 / EVAL_BG_FRACTION)}


def fit_weights(samples: dict[str, dict], image_ids) -> np.ndarray:
    """Pesos de la regresión logística con los píxeles de entrenamiento de `image_ids`."""
    from .stats import fit_logistic

    x = np.concatenate([samples[i]["x"] for i in image_ids])
    y = np.concatenate([samples[i]["y"] for i in image_ids])
    return fit_logistic(x, y, ridge=1e-3)


def fit_weights_l1(samples: dict[str, dict], image_ids, groups: dict, n_lambdas: int = 25
                   ) -> tuple[np.ndarray, float, dict]:
    """Pesos con penalidad L1 (stats.fit_logistic_l1), con λ elegido sin mirar afuera de `image_ids`.

    λ se elige por validación cruzada con los grupos `groups` (imagen → grupo;
    las personas de un grupo quedan juntas): para cada grupo, se ajusta la ruta
    de λ con los otros y se mide la devianza (stats.logistic_deviance) en sus
    píxeles de entrenamiento. Se toma el λ más grande cuya devianza media no
    supera a la mínima en más de un error estándar (regla de un error
    estándar; Hastie, Tibshirani y Friedman, 2009, sección 7.10): el modelo
    más simple que no se distingue del mejor. Después se ajusta con todas las
    imágenes de `image_ids`.

    Devuelve (pesos, λ elegido, detalle con la ruta: λ, devianza media, error
    estándar y mapas activos con todas las imágenes).
    """
    from .stats import fit_logistic_l1, l1_lambdas, logistic_deviance

    ids = list(image_ids)
    x = np.concatenate([samples[i]["x"] for i in ids])
    y = np.concatenate([samples[i]["y"] for i in ids])
    lams = l1_lambdas(x, y, n_lambdas)
    keys = sorted({groups[i] for i in ids})
    dev = np.zeros((len(keys), len(lams)))
    for gi, g in enumerate(keys):
        tr = [i for i in ids if groups[i] != g]
        te = [i for i in ids if groups[i] == g]
        xtr = np.concatenate([samples[i]["x"] for i in tr])
        ytr = np.concatenate([samples[i]["y"] for i in tr])
        xte = np.concatenate([samples[i]["x"] for i in te])
        yte = np.concatenate([samples[i]["y"] for i in te])
        w = None
        for li, lam in enumerate(lams):
            w = fit_logistic_l1(xtr, ytr, lam, w0=w)
            dev[gi, li] = logistic_deviance(xte, yte, w)
    mean = dev.mean(axis=0)
    se = dev.std(axis=0, ddof=1) / np.sqrt(len(keys))
    best = int(np.argmin(mean))
    chosen = int(np.flatnonzero(mean <= mean[best] + se[best])[0])     # λ de mayor a menor
    w, active = None, []
    for lam in lams[: chosen + 1]:
        w = fit_logistic_l1(x, y, lam, w0=w)
        active.append(int(np.count_nonzero(w[1:])))
    return w, float(lams[chosen]), {"lambdas": lams, "deviance": mean, "se": se, "best": float(lams[best]),
                                    "active_path": active}


def _weighted_quantile(v: np.ndarray, w: np.ndarray, q: float) -> float:
    o = np.argsort(v)
    return v[o][np.searchsorted(np.cumsum(w[o]) / w.sum(), q)]


def _threshold_scores(samples: dict[str, dict], weights: np.ndarray | None, image_ids) -> dict:
    """Puntaje de la muestra para el umbral: la probabilidad con `weights`, o el
    detector de líneas solo (la referencia) si `weights` es None."""
    from .stats import predict_logistic

    ref = SEGMENT_FEATURES.index(SEGMENT_REFERENCE_FILTER)
    return {i: predict_logistic(samples[i]["x_thr"], weights) if weights is not None
            else samples[i]["x_thr"][:, ref].astype(np.float64) for i in image_ids}


def choose_fraction(samples: dict[str, dict], weights: np.ndarray | None, image_ids,
                    fractions=FRACTIONS) -> float:
    """La fracción de `fractions` con el mejor Matthews medio en `image_ids`.

    En cada imagen se marca la fracción más alta del puntaje (cuantil con los
    pesos de la muestra) y Matthews se estima con weighted_matthews. Con
    `weights` None el puntaje es el de la referencia.
    """
    from .evaluation import weighted_matthews

    image_ids = list(image_ids)
    scores = _threshold_scores(samples, weights, image_ids)

    def mean_matthews(f):
        return np.mean([weighted_matthews(scores[i] > _weighted_quantile(scores[i], samples[i]["w_thr"], 1 - f),
                                          samples[i]["y_thr"], samples[i]["w_thr"]) for i in image_ids])
    return float(max(fractions, key=mean_matthews))


def choose_value(samples: dict[str, dict], weights: np.ndarray | None, image_ids) -> float:
    """El valor fijo del puntaje con el mejor Matthews medio en `image_ids` (como en 05b).

    Las candidatas son 60 cuantiles, de 0,70 a 0,995, de los puntajes de todas
    las imágenes de `image_ids` juntas. Con `weights` None el puntaje es el de
    la referencia.
    """
    image_ids = list(image_ids)
    return choose_value_scores(_threshold_scores(samples, weights, image_ids), samples, image_ids)


def choose_value_scores(scores: dict, samples: dict[str, dict], image_ids) -> float:
    """choose_value con los puntajes ya calculados en la muestra para el umbral de cada imagen.

    `scores[i]` es el puntaje de los píxeles de samples[i]["x_thr"] según
    cualquier modelo (por ejemplo, la probabilidad de un Random Forest).
    """
    from .evaluation import weighted_matthews

    image_ids = list(image_ids)
    grid = np.quantile(np.concatenate([scores[i] for i in image_ids]), np.linspace(0.70, 0.995, 60))

    def mean_matthews(t):
        return np.mean([weighted_matthews(scores[i] > t, samples[i]["y_thr"], samples[i]["w_thr"])
                        for i in image_ids])
    return float(max(grid, key=mean_matthews))


def save_weights(weights: np.ndarray, path: Path = WEIGHTS_PATH, note: str = "",
                 fraction: float = SEGMENT_FRACTION, value: float | None = None,
                 background: str = SEGMENT_BACKGROUND_MODE,
                 feature_names: list[str] = SEGMENT_FEATURES) -> None:
    """Guarda los pesos con los nombres de los mapas, para que el script los pueda usar.

    También guarda la fracción y el valor fijo elegidos con las mismas imágenes
    (la regla se cierra en la etapa 8; plan, desvíos 14.5 y 14.7) y el modo de
    normalización del fondo con el que se calcularon los mapas (etapa 5g): los
    pesos solo valen con ese modo.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"features": list(feature_names), "intercept": float(weights[0]),
            "coefficients": [float(w) for w in weights[1:]], "fraction": fraction, "value": value,
            "background": background, "note": note}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_weights(path: Path = WEIGHTS_PATH) -> np.ndarray:
    """Pesos guardados con save_weights, en el orden de sus mapas (load_feature_names)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if len(data["coefficients"]) != len(data["features"]):
        raise ValueError("El archivo de pesos tiene distinta cantidad de coeficientes que de mapas")
    return np.array([data["intercept"], *data["coefficients"]])


def load_feature_names(path: Path = WEIGHTS_PATH) -> list[str]:
    """Mapas con que se ajustaron los pesos guardados (26 en congelado-test; los de config después de 5h)."""
    return list(json.loads(Path(path).read_text(encoding="utf-8"))["features"])


MASK_CACHE = ROOT / "results" / "cache" / "mascaras_cv"


def save_dev_masks(image_id: str, masks: dict[str, np.ndarray], cache: Path = MASK_CACHE) -> None:
    """Guarda las máscaras de desarrollo de una imagen (comprimidas bit a bit)."""
    cache.mkdir(parents=True, exist_ok=True)
    shape = next(iter(masks.values())).shape
    np.savez_compressed(cache / f"{image_id}.npz", shape=np.array(shape),
                        **{k: np.packbits(v.ravel()) for k, v in masks.items()})


def load_dev_mask(image_id: str, kind: str = "combinación", cache: Path = MASK_CACHE) -> np.ndarray:
    """Máscara de desarrollo guardada por save_dev_masks.

    `kind` es "combinación" (algoritmo final) o "referencia" (detector de
    líneas solo), con la fracción fija; con " valor fijo" al final ("combinación
    valor fijo", "referencia valor fijo"), con el valor fijo. Cada imagen se
    segmentó con los pesos y el umbral de la vuelta de validación cruzada en la
    que quedó afuera (notebooks/05d).
    """
    z = np.load(cache / f"{image_id}.npz")
    shape = tuple(z["shape"])
    return np.unpackbits(z[kind])[: shape[0] * shape[1]].reshape(shape).astype(bool)


# --- Algoritmo final con la regla del umbral cerrada (etapa 8; desvío 14.7) ---

def final_threshold(rule: str, saved: dict, reference: bool = False) -> tuple[float | None, float | None]:
    """(fracción, valor) que usa el algoritmo final según la regla `rule` y lo guardado.

    Con "valor fijo" devuelve (None, valor guardado): el de la combinación o,
    con `reference`, el de la referencia clásica ("reference_value"). Con
    "fracción fija" devuelve (fracción guardada, None). Falla si falta el valor.
    """
    if rule == "fracción fija":
        return saved["fraction"], None
    if rule != "valor fijo":
        raise ValueError(f"Regla del umbral desconocida: {rule!r}")
    key = "reference_value" if reference else "value"
    if saved.get(key) is None:
        raise ValueError(f"Falta {key!r} en los pesos guardados (save_weights / save_reference_value)")
    return None, float(saved[key])


def load_background(path: Path = WEIGHTS_PATH) -> str:
    """Modo de normalización del fondo con el que se ajustaron los pesos guardados.

    Los pesos anteriores a la etapa 5g no lo guardaban: se ajustaron con la resta.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("background", "resta")


def load_threshold(path: Path = WEIGHTS_PATH) -> dict:
    """Fracción y valores fijos guardados junto con los pesos (save_weights, save_reference_value)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {"fraction": data.get("fraction"), "value": data.get("value"),
            "reference_value": data.get("reference_value")}


def save_reference_value(value: float, path: Path = WEIGHTS_PATH) -> None:
    """Agrega al archivo de pesos el valor fijo de la referencia clásica (detector de líneas solo).

    Es el que da choose_value(samples, None, ids) con todo desarrollo, como el
    de la combinación. Así la referencia usa la misma regla de umbral (plan, sección 10).
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data["reference_value"] = float(value)
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def segment_final(rgb: np.ndarray, reference: bool = False, return_score: bool = False,
                  path: Path = WEIGHTS_PATH):
    """El algoritmo final tal como se congela: pesos guardados y la regla SEGMENT_THRESHOLD_RULE.

    Con `reference`, la referencia clásica con la misma regla. Es la función
    que usan el script y la evaluación en prueba; segment_image y
    segment_reference siguen sirviendo con pesos y umbrales explícitos. La
    normalización del fondo es la guardada con los pesos (load_background), no
    la de config: así los pesos congelados se usan siempre con el modo con que
    se ajustaron.
    """
    from .config import SEGMENT_THRESHOLD_RULE

    fraction, value = final_threshold(SEGMENT_THRESHOLD_RULE, load_threshold(path), reference)
    background, names = load_background(path), load_feature_names(path)
    if reference:
        return segment_reference(rgb, fraction=fraction, value=value, background=background)
    return segment_image(rgb, load_weights(path), fraction=fraction, value=value,
                         return_score=return_score, background=background, feature_names=names)
