import importlib.util

import numpy as np
import pytest

from src import final as F

HAS_DTCWT = importlib.util.find_spec("dtcwt") is not None


def test_reorder_ordena_de_mayor_a_menor_en_cada_nivel():
    rng = np.random.default_rng(0)
    mag = rng.random((5, F.DTCWT_LEVELS * 6))
    r = F.reorder(mag).reshape(5, F.DTCWT_LEVELS, 6)
    assert np.all(np.diff(r, axis=2) <= 0)
    assert np.allclose(np.sort(r, axis=2), np.sort(mag.reshape(5, F.DTCWT_LEVELS, 6), axis=2))


def test_reorder_no_depende_del_orden_de_las_orientaciones():
    rng = np.random.default_rng(1)
    mag = rng.random((4, F.DTCWT_LEVELS, 6))
    rotated = np.roll(mag, 2, axis=2)                     # el mismo vaso, girado 2 orientaciones
    assert np.allclose(F.reorder(mag.reshape(4, -1)), F.reorder(rotated.reshape(4, -1)))


def test_final_features_toma_las_columnas_por_nombre():
    names = ["otra"] + F.NEEDED[::-1] + ["fase"]          # otro orden y columnas de más
    rng = np.random.default_rng(2)
    x = rng.random((7, len(names)))
    f = F.final_features(x, names)
    assert f.shape == (7, len(F.FEATURES)) == (7, 62)
    assert np.allclose(f[:, :len(F.FILTERS)], x[:, [names.index(n) for n in F.FILTERS]])
    assert np.allclose(f[:, len(F.FILTERS):], F.reorder(x[:, [names.index(n) for n in F.MAGNITUDES]]))


def _fake_samples(n_images=6, n=300, seed=3):
    """Muestras sintéticas con las columnas NEEDED: los vasos tienen más alto el primer filtro."""
    rng = np.random.default_rng(seed)
    samples, groups = {}, {}
    for k in range(n_images):
        def block(m):
            y = rng.random(m) < 0.5
            x = rng.normal(size=(m, len(F.NEEDED))).astype(np.float32)
            x[:, 0] += 1.5 * y
            return x, y
        x, y = block(n)
        xt, yt = block(n)
        samples[f"{k:02d}_h"] = {"x": x, "y": y, "x_thr": xt, "y_thr": yt, "w_thr": np.ones(n)}
        groups[f"{k:02d}_h"] = k % 3
    return samples, groups


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    samples, groups = _fake_samples()
    fit = F.fit_final(samples, list(samples), groups, F.NEEDED, n_jobs=1)
    d = tmp_path_factory.mktemp("modelos")
    path, rf_path = d / "modelo_final.json", d / "modelo_final_E.joblib"
    F.save_final(fit, "prueba", path=path, rf_path=rf_path)
    fit["C"] = F.fit_c(samples, list(samples), F.NEEDED, n_jobs=1)
    F.save_c(fit["C"], path=path, rf_path=d / "modelo_final_C.joblib")
    return samples, fit, path, rf_path


def test_guardar_y_cargar_da_las_mismas_probabilidades(fitted):
    samples, fit, path, _ = fitted
    x = samples["00_h"]["x_thr"]
    f = F.final_features(x, F.NEEDED)
    e, b = F.load_final("E", path), F.load_final("B", path)
    assert e["value"] == pytest.approx(fit["E"]["value"]) and b["value"] == pytest.approx(fit["B"]["value"])
    assert np.allclose(F.predict_final(e, x), fit["E"]["model"].predict_proba(f)[:, 1])
    assert np.allclose(F.predict_final(b, x), F._logistic(f, fit["B"]["weights"]), atol=1e-6)


def test_c_usa_solo_los_filtros_y_no_toca_e_ni_b(fitted):
    samples, fit, path, _ = fitted
    x = samples["00_h"]["x_thr"]
    c = F.load_final("C", path)
    assert c["rf"].n_features_in_ == len(F.FILTERS) == 26
    assert c["value"] == pytest.approx(fit["C"]["value"])
    expected = fit["C"]["model"].predict_proba(x[:, :len(F.FILTERS)])[:, 1]
    assert np.allclose(F.predict_final(c, x), expected)                      # con todas las columnas
    assert np.allclose(F.predict_final(c, x[:, :len(F.FILTERS)]), expected)   # o solo con los filtros
    assert F.maps_for("C") == F.FILTERS and F.maps_for("E") == F.maps_for("B") == F.NEEDED
    e = F.load_final("E", path)                                               # E sigue igual después de agregar C
    assert np.allclose(F.predict_final(e, x),
                       fit["E"]["model"].predict_proba(F.final_features(x, F.NEEDED))[:, 1])


def test_cargar_falla_si_el_random_forest_cambio(fitted, tmp_path):
    _, _, path, rf_path = fitted
    (tmp_path / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / rf_path.name).write_bytes(rf_path.read_bytes() + b"x")
    with pytest.raises(ValueError):
        F.load_final("E", tmp_path / path.name)
    with pytest.raises(ValueError):
        F.load_final("D", path)


@pytest.mark.skipif(not HAS_DTCWT, reason="falta dtcwt (se instala aparte; ver requirements.txt)")
def test_segment_final_model_da_una_mascara_del_tamano_de_la_foto(fitted):
    from src.fov import detect_fov_robust
    from tests.test_pipeline import _fake_fundus

    _, _, path, _ = fitted
    rgb, _, _ = _fake_fundus()
    auto = detect_fov_robust(rgb)
    for model in F.MODELS:
        mask, prob = F.segment_final_model(rgb, model, return_score=True, path=path)
        assert mask.shape == prob.shape == rgb.shape[:2] and mask.dtype == bool
        assert not mask[~auto].any() and not prob[~auto].any()
