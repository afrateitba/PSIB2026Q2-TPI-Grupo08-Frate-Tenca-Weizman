# Plan del trabajo final (escrito antes de correr la comparación)

Grupo 08 · PSIB 2026Q2 · 4/12/2026. Resume las decisiones del [plan integrado](https://claude.ai/artifact/5jy4Wk4yi1da4LYzgqvPYW) y fija las reglas antes de ver los resultados de `notebooks/05s_comparacion.ipynb`.

## Pregunta

¿Agregar la DT-CWT a los filtros del TPI y usar un Random Forest mejora la **detección general** de vasos frente a la versión 2 del TPI? La prioridad es la detección general (AUC y Matthews). La sensibilidad en vasos finos se informa como análisis posterior y no decide.

## Datos y evaluación

- **Desarrollo:** las 30 imágenes de 18 personas, con los 5 grupos de personas del TPI. Validación cruzada: en cada vuelta se entrena con 4 grupos y se mide en el que queda afuera, a resolución original, en el campo de visión de la base.
- **Prueba:** las 15 imágenes de 10 personas, **una sola vez**, con todo congelado. Es el **segundo uso** de ese conjunto: el primero fue la versión 1 (`congelado-test`), cuyo resultado sigue siendo el oficial del TPI. Nada se ajusta después de ver prueba.
- **Intervalos:** al 95 %, remuestreando personas enteras (`stats.person_bootstrap_means`).

## Lo común a todos los modelos

| Paso | Qué se usa | De dónde sale |
| --- | --- | --- |
| Preprocesamiento | Verde a la mitad de resolución, Wiener con el ruido estimado, división por el fondo | Versión 2 (`05g`, `05k`, `05o`) |
| Filtros | Los 26 mapas del TPI | TPI (`05e`) |
| DT-CWT | 6 niveles; magnitud y fase de las 6 orientaciones, sin reordenar | Sadeghzadeh et al. 2010 (leído); `05q` |
| Normalización | Cada mapa por imagen (media 0, desvío 1) | Soares et al. 2006 (leído) |
| Muestra | 3000 de vaso (1000 por clase de grosor) y 3000 de fondo por imagen | Sadeghzadeh et al. 2010; `05p` |
| Umbral | Valor fijo de mayor Matthews en la muestra de entrenamiento | TPI (`choose_value_scores`) |
| Limpieza | Ninguna | El TPI no tiene |

*(5/12: en E y B′ la DT-CWT va sin fase y con las magnitudes reordenadas; ver "Cambios después de 05s, antes de prueba", punto 2.)*

## Los cuatro modelos (tabla 2 × 2)

| Fila | Modelo | Características |
| --- | --- | --- |
| A | Regresión logística con L1 (la versión 2, referencia) | 26 filtros |
| B | Regresión logística con L1 | 26 filtros + DT-CWT: magnitud, y la fase como coseno y seno |
| C | Random Forest | 26 filtros |
| D | Random Forest | 26 filtros + DT-CWT: magnitud y fase |

*(5–6/12: se agregaron E y B′, con la DT-CWT reordenada y sin fase, y B y D no van a prueba. Ver "Cambios después de 05s, antes de prueba".)*

- **Regresión con L1:** λ por validación cruzada por personas dentro del entrenamiento, regla de un error estándar (`05m`).
- **Random Forest:** 100 árboles (`05r`), árboles completos (hoja mínima 1; Breiman 2001), semilla del proyecto. **Variables por corte** en cada vuelta, con el error fuera de la bolsa del entrenamiento: la raíz del número de variables, salvo que su mitad o su doble mejoren ese error al menos un 5 % relativo (criterio de `tuneRF`, Probst et al. 2019).

## Medidas

Por imagen, en las personas de afuera: **AUC** (`metrics.auc`, con todos los píxeles), **Matthews**, Dice de línea central, sensibilidad, especificidad, precisión y segundos por foto. Por grupo (sanos, retinopatía, glaucoma). Análisis posterior: sensibilidad de línea central en vasos finos.

## Reglas de decisión

1. **Mejora frente a A:** AUC +0,005 o más, o Matthews +0,005 o más, con un intervalo que no incluye el cero.
2. **No empeora lo demás:** AUC, Matthews y Dice de línea central no bajan más de 0,01 (límite inferior del intervalo > −0,01).
3. **Efectos por separado** (descriptivo): DT-CWT = B − A y D − C; Random Forest = C − A y D − B.
4. **Modelo que se entrega:** entre las filas que cumplen 1 y 2, la de mayor AUC; entre las que no son inferiores a ella (−0,01), la más rápida en segundos por foto. Si ninguna cumple, se entrega la versión 2.
5. **Prueba:** se corren las cuatro filas y la versión 1, una sola vez. Se informan las diferencias con la versión 2 y con la versión 1. *(6/12: cambia; ver "Cambios después de 05s, antes de prueba", punto 7.)*

## Cambios después de `05s`, antes de prueba (5–6/12)

Todo con desarrollo; la prueba no se abrió. Cada paso tuvo su regla escrita y subida antes de correr.

1. **Por qué la DT-CWT cruda no aportó** (`05t`, descriptivo). La fase es casi ruido: sola da AUC 0,513. Las magnitudes repiten en gran parte lo que miden los filtros.
2. **E** (`05u`): Random Forest con los 26 filtros y las magnitudes de la DT-CWT **ordenadas de mayor a menor en cada nivel**, sin fase (62 características). El orden hace que no dependan de la dirección del vaso (Hill et al., 2000). E − A: AUC +0,0060 y Matthews +0,0092, así que mejora a la versión 2. E − C: AUC +0,0012 (+0,0010 a +0,0015), Matthews +0,0037 (+0,0014 a +0,0059), Dice de línea central +0,0075 (+0,0058 a +0,0093), precisión −0,016 y vasos finos +0,026.
3. **B′** (`05v`): regresión logística con L1 con las mismas 62 características. No mejora a A (AUC +0,0003), pero no es inferior (límites inferiores: AUC +0,0001, Matthews −0,0007, Dice −0,0005). Separa los efectos: la DT-CWT reordenada casi no aporta en un modelo lineal (B′ − A) y el Random Forest aporta la mayor parte (E − B′: AUC +0,0058, vasos finos +0,117).
4. **Modelo que se entrega: E. Es un desvío de la regla 4.** La regla 4 elige **C**: las diferencias con E son menores al margen de 0,01, así que C no es inferior a E (límites inferiores: AUC −0,0015, Matthews −0,0059, Dice −0,0093), y la regla desempata por velocidad (C tarda 27,7 segundos por foto; E, 34,1). Se entrega E por tres razones:
   - **E es igual o mejor que C en todas las medidas principales, de forma constante:** AUC +0,0012 (mejor en las 30 imágenes), Matthews +0,0037 y Dice de línea central +0,0075 (mejor en 28 de 30), con los intervalos por encima de cero. Solo baja la precisión (−0,016): E dibuja los vasos un poco más anchos (`05w`).
   - **El desempate por velocidad no corresponde acá.** Se pensó para elegir entre opciones equivalentes la más simple. La diferencia es de 6 segundos por foto, en un algoritmo que se corre sobre fotos guardadas.
   - **Solo E responde la pregunta del proyecto** (si la DT-CWT mejora al TPI), que es también lo que pide la consigna. Con C, el algoritmo entregado no usaría la técnica nueva.
   Como apoyo, no como criterio: E encuentra más vasos finos (+0,026; mejor en 29 de 30), que eran la limitación principal del TPI. La decisión se tomó antes de abrir la prueba, y C se evalúa igual en prueba.
5. **Segundo modelo: B′.** Es de otro tipo que E (lineal contra no lineal) y usa las mismas características.
6. **Modelos finales** (`05x`, `src/final.py`): E, B′ y C ajustados con las 30 imágenes, como en cada vuelta. Están en `models/modelo_final.json`, `models/modelo_final_E.joblib` y `models/modelo_final_C.joblib`.
7. **La regla 5 cambia.** En prueba se corren **E, B′, C, A (la versión 2) y la versión 1**, una sola vez. B y D no se corren: usan la DT-CWT cruda con fase, que `05t` descartó; E y B′ las reemplazan. Se informan E − A (mejora sobre la versión 2), E − C (aporte de la DT-CWT con el mismo modelo), E − B′ (aporte del Random Forest con las mismas características) y E − versión 1. Ningún resultado de prueba cambia el modelo que se entrega.

## Desvíos declarados

- Segundo uso del conjunto de prueba.
- 4/12: la prioridad pasó a la detección general (AUC). La regla de los árboles (`05r`) se cambió del Matthews estimado al AUC fuera de la bolsa antes de ver su resultado (`a0da186`); con la regla anterior habrían quedado 200 árboles.
- Varias rondas de desarrollo se decidieron con las mismas 30 imágenes: los números de desarrollo son optimistas; la estimación que vale es la de prueba.
- 5/12: se agregaron E y B′ después de ver `05s` y `05t` (punto 2 y 3 de arriba). Son rondas de desarrollo extra con las mismas 30 imágenes.
- 5/12: se entrega E en lugar de C, que elige la regla 4 (punto 4 de arriba).
- 6/12: la regla 5 cambia las filas que se corren en prueba (punto 7 de arriba).
