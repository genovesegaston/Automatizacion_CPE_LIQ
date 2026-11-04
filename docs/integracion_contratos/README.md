# Integración de contratos, entregas, LPG y proyección comercial — Macondo SRL

Prototipo (Fases 1 a 3 del documento *PROMPT MAESTRO DE EJECUCIÓN*, v1.0) construido como un Google Sheet
nuevo, **INTEGRACION CONTRATOS LPG MACONDO**, que lee las tres fuentes en modo solo lectura y calcula todo con
fórmulas trazables. Reglas `R1.0-2026-11`. Copias de las fuentes analizadas: exportadas el 2026-11-03.

> Estado: prototipo para validación de ADMI-INF, Finanzas y Dirección. **No es producción.** Las hipótesis
> provisionales están aisladas en `PARAMETROS` (fondo amarillo) y ninguna decisión de la sección 11 se dio por
> aprobada.

## 1. Instalación

El Google Sheet destino ya existe (vacío). La estructura se instala con Apps Script porque el conector de Drive
disponible solo permite crear archivos, no editarlos:

1. Abrir el Google Sheet **INTEGRACION CONTRATOS LPG MACONDO** > *Extensiones* > *Apps Script*.
2. Reemplazar el contenido de `Código.gs` por [`apps_script/Instalador.gs`](apps_script/Instalador.gs) completo y guardar.
3. Ejecutar `instalarIntegracion` y aceptar los permisos (solo escribe en esa planilla).
4. Volver a la planilla (aparece el menú **Macondo**) y seguir la hoja `LEEME`:
   - en las celdas que muestren `#REF!` hacer clic en **Permitir acceso** (tres fuentes);
   - revisar y congelar el maestro (*Macondo > Congelar maestro de contratos*);
   - aprobar alias, equivalencias y granos pendientes;
   - *Macondo > Activar bitácora de ediciones* y *Proteger hojas calculadas*.

El instalador se regenera, con los mismos datos semilla, desde exportaciones `.xlsx` de las fuentes:

```bash
python -m afip_arca_sync.integracion_contratos --cereales CEREALES.xlsx --contratos26 CONTRATOS2026.xlsx --cpe cpe_lpg.xlsx
```

Eso reescribe `apps_script/Instalador.gs` y `diagnostico.json`.

## 2. Diagnóstico de las fuentes (Fase 1)

Cifras de las copias del 2026-11-03 (`diagnostico.json`). Recalcular al cambiar las fuentes.

| Fuente | Hallazgo | Cifra |
|---|---|---|
| CEREALES `CONTRATOS` | Contratos (24/25: 35, 25/26: 69, 26/27: 16) | 120 |
| | Nº de contrato cargado en la columna CORREDOR en lugar de Nº COMPROBANTE | 37 filas |
| | Sin número de contrato | 3 |
| | Referencias descriptivas sin Nº formal (p. ej. `AGD VENTA JULIO`, `BUNGE FERTI`) | 14 |
| | Condición "Fijado" sin precio en ninguna fuente | 10 |
| | Condición "a fijar" con precio cargado (Bayer 0876207597 / 0876206667, Macro 119039) | 3 |
| | Fijación discrepante CEREALES vs PLANILLA (Zinc 025-26-70: 500 vs 1.000 tn) | 1 |
| | Estado derivado: activos / pendientes de fijación | 84 / 36 |
| `cpe_lpg…` `LPG` | Comprobantes (480 LPG + 99 ajustes), COE duplicados | 579, 0 |
| | LPG con `numeroContrato` en RAW_JSON (es el Nº de registro ARCA, no el Nº comercial) | 43 de 480 |
| | `NRO_CONTRATO` visible: vacío en todas las LPG; presente en 25 ajustes | — |
| | `esCanje`: N / T / vacío | 377 / 85 / 18 |
| | Ajustes sin kilos (afectan solo importes) / con kilos | 95 / 4 |
| CEREALES `LIQ.2024` | Filas; COE repetidos | 916; 4 |
| | LPG de ARCA presentes en LIQ.2024 / con Nº de contrato | 462 / 323 |
| | Nº de contrato mal tipeado (10000485354 en vez de 1000485354) | 1 caso, 10 movimientos |
| CEREALES `PRINCIPAL` + `LAJITAS` | Movimientos de venta / carta de ajuste | 3.044 |
| | Peso verificado con CPE / con diferencia contra CPE / declarado sin CPE / no verificable (vacío o 30.000 kg) | 1.600 / 104 / 1.277 / 63 |
| | CTG repartidos en varias filas (no son duplicados: lotes o contratos distintos) | 208 CTG |
| | Sin contrato asignado / con referencia que no existe en el maestro | 1.864 / 42 |
| | Fórmula de respaldo `30000` cuando el peso no está en la CPE | 1.159 celdas con esa fórmula |

**Riesgos priorizados**

1. El número de contrato que informa ARCA no coincide con el número comercial: sin tabla de equivalencias el
   cruce automático es casi nulo (43 de 480 LPG lo traen y ninguno coincide literalmente con el maestro).
2. La imputación actual descansa en `LIQ.2024`, hecha a mano y con nombres de contraparte libres
   (MONSANTO vs AGRO BAYER), lo que explica el 0 liquidado del contrato 876140738 en `INFO_CONTRATOS`.
3. Un mismo número ARCA aparece imputado a dos contratos distintos (`504202567911127` → 26/01739/0 y 26/02596/9;
   `556202577797427` → 10000485354 y BUNGE SOJA AGOSTO): equivalencia ambigua, se bloquea.
4. 63 movimientos con peso no verificable (30.000 kg de respaldo o vacío) inflarían entregas.
5. 146 LPG de compradores sin contrato en el maestro (Surfood, Agronor, Agroseis, Humboldt…): son ventas fuera
   de contrato que hoy no tienen registro de operación puntual.
6. `PLANILLA` suma canjes en `NETO A COBRAR` y tiene `PxQ` inconsistentes; el libro los marca en `CONCILIACION_PLANILLA`.

## 3. Diseño (Fase 2)

| Hoja | Tipo | Contenido |
|---|---|---|
| `LEEME` | guía | Primer uso, niveles, convenciones, cierre mensual, descripción de cada hoja |
| `TABLERO_DIRECCION` | salida | 24 meses × plan original, obligación activa, pendiente de fijación, arrastre, proyección, entregas, liquidaciones validadas y propuestas, saldo, spot, ingreso comercial (ventas) y valor de canjes (no caja); filtros de grano, campaña y tipo; resumen de cartera |
| `CONTROL_ADMI` | salida | Indicadores de la sección 10.C y lista de contratos con alertas |
| `COLA_LPG`, `COLA_ENTREGAS` | salida | Excepciones con motivo y siguiente acción |
| `CONTRATOS_MAESTRO` | maestro | A:Z datos del contrato (ID estable `CTR-nnnn`); AA en adelante calculado: CUIT, código de grano, estado contractual, obligación activa, entregas, liquidaciones, pendientes, excedente, valor, alertas |
| `EVENTOS_CONTRATO` | entrada | Fijaciones, anulaciones y reprogramaciones con autorización; el contrato original no se edita |
| `OPERACIONES_PUNTUALES` | entrada | Ventas spot ordenadas por Dirección |
| `LPG_NORMALIZADAS` | staging + motor | Una fila por COE (IMPORTRANGE de `LPG`, campos extraídos de RAW_JSON) y el motor de asociación |
| `DECISIONES_LPG` | entrada | Imputaciones manuales de ADMI-INF (permite repartir una LPG, revertir sin borrar) |
| `IMPUTACIONES_LPG` | salida | Libro de imputaciones: motor (A y B) + decisiones validadas; idempotente |
| `ENTREGAS_FISICAS` | staging | Movimientos de venta de PRINCIPAL y PRINCIPAL LAJITAS con peso verificado contra la CPE |
| `REPROGRAMACION_MENSUAL` | cálculo | Contrato × mes con arrastre de saldos |
| `CONCILIACION_PLANILLA` | control | PLANILLA y CONTRATOS 2627 contra el maestro integrado |
| `EQUIVALENCIAS_CONTRATOS`, `EQUIVALENCIAS_SUGERIDAS` | maestro | Referencia externa → contrato, con estado y validador; sugerencias calculadas desde LIQ.2024 |
| `ALIAS_CONTRAPARTES`, `MAESTRO_CONTRAPARTES`, `DICCIONARIO_GRANOS` | maestro | Nombres internos → CUIT / código de grano ARCA |
| `PARAMETROS` | entrada | IDs de fuentes, fecha de corte, hipótesis provisionales |
| `PRUEBAS` | control | Casos T01–T12 recalculados en vivo |
| `HIST_PROYECCION`, `AUDITORIA` | registro | Cortes congelados y bitácora (Apps Script) |
| `STG_CONTRATOS`, `STG_CP`, `STG_LIQ2024` | staging | Lecturas normalizadas de las fuentes |
| `FUENTES_DE_DATOS` | registro | Origen de cada tabla |

**Motor LPG ↔ contratos** (`LPG_NORMALIZADAS`, réplica en `motor.decidir_lpg`):

1. Decisión manual validada en `DECISIONES_LPG` → nivel A.
2. Imputación histórica de `LIQ.2024` (si `P_LIQ2024_VALIDADO = SI`) o número ARCA que existe en el maestro o
   tiene equivalencia **aprobada**.
3. Equivalencia propuesta (tabla o sugerida) → a lo sumo nivel B.
4. Sin referencia: candidatos por CUIT + código de grano + campaña (no anulados). Uno → B; varios → C; ninguno → C
   (`PENDIENTE_IDENTIFICACION`).
5. Cualquier contradicción de CUIT, grano, campaña o contrato anulado → C. Referencia que apunta a más de un contrato → C.
6. Nivel A además exige alias de contraparte **aprobado**. Ajustes sin kilos → AJ (no imputan toneladas).

**Arrastre** (`REPROGRAMACION_MENSUAL`, réplica en `motor.proyeccion_contrato`): pendiente al inicio del mes =
obligación activa − entregas verificadas previas; en meses posteriores al mes base es arrastre recibido; antes del
mes de corte la proyección muestra lo pendiente de ese mes; desde el corte el saldo se proyecta una sola vez, en
max(mes base, mes de corte). El mes y las toneladas originales nunca cambian. Contratos pendientes de fijación y
anulados tienen obligación 0.

**Pesos**: la CPE de ARCA (`PESO_NETO_DESCARGA`) prevalece; un CTG repartido en varias filas se compara por su suma
y el peso CPE se prorratea; 30.000 kg sin CPE o kilos vacíos → `PESO_NO_VERIFICADO` (no suma).

## 4. Resultados del motor sobre los datos reales (Fase 4, réplica Python)

| Escenario | A | B | C | AJ |
|---|---|---|---|---|
| Alias como están (solo los iguales al padrón aprobados) | 82 | 227 | 175 | 95 |
| Si ADMI-INF aprueba los alias propuestos | 309 | 0 | 175 | 95 |

Nivel C: 146 sin candidato, 11 con varios candidatos, 8 referencias ambiguas, 6 contradicciones
(1 de grano —T03—, 5 de CUIT: LPG de BLEXA imputadas en LIQ.2024 a contratos de Petroandina), 4 ajustes con kilos.

| Caso | Resultado de la réplica |
|---|---|
| T01 Monsanto / Agro Bayer | 9 LPG, 411,316 tn, nivel A, sin doble conteo (el CUIT de ARCA es el de Agro Bayer) |
| T02 Nº ARCA 7202689696227 | Asociado a 1000516784 vía LIQ.2024; nivel B hasta aprobar el alias BUNGE |
| T03 COE 330131351678 | Nivel C por GRANO DISTINTO (maíz liquidado contra contrato de soja de Huevos K) |
| T04 Bunge soja/maíz | 11 LPG con varios candidatos, ninguna imputada |
| T05 Contratos a fijar | 20 contratos "a fijar", ninguno activo |
| T06, T07, T08, T10, T11, T12 | Cubiertos por fórmulas de `PRUEBAS` y tests (`tests/unit/test_integracion_contratos.py`) |
| T09 Ajustes | Sin efecto en toneladas; 4 con kilos quedan para revisión |

Estas cifras salen de la réplica Python; **falta cotejarlas en el Google Sheet** una vez instalado y con acceso a
las fuentes (la hoja `PRUEBAS` y `CONTROL_ADMI` deben dar los mismos valores).

## 5. Decisiones pendientes (sección 11) y cómo quedaron en el prototipo

| # | Decisión | Prototipo |
|---|---|---|
| 1 | Fijación parcial | Soportada: obligación = suma de fijaciones aprobadas (tope: comprometido) |
| 2 | LPG previas a la fijación | Se imputan igual; el contrato muestra alerta "ENTREGAS SIN FIJACION" |
| 3 | Rollover | Mes siguiente por defecto (`P_REGLA_ARRASTRE`); Dirección reprograma con evento `REPROGRAMACION_MES` |
| 4 | Base de la previsión comercial | Toneladas pendientes de entrega × precio fijado ponderado; liquidado pendiente se muestra aparte |
| 5 | Monedas | Contratos en USD, LPG en ARS; sin conversión |
| 6 | Canjes | Valor informado aparte como "no caja"; nunca suma ingreso |
| 7 | Tolerancia de exceso | `P_TOL_EXCESO_TN = 0` (todo excedente se alerta) |
| 8 | Anulaciones con ejecución | Detiene obligación futura; conserva entregas y LPG |
| 9 | Contrapartes | Alias propuestos con evidencia; solo los iguales al padrón ARCA aprobados por regla |
| 10 | Venta spot | Hoja propia con autorización de Dirección; vínculo LPG por `DECISIONES_LPG` |
| 11 | División de LPG | Una fila por destino en `DECISIONES_LPG`; control de suma ≤ LPG |
| 12 | LPG ajustadas | Sin kilos: no afectan toneladas; con kilos: excepción |
| 13 | Fuente de verdad del peso | CPE > planilla; declarado sin CPE cuenta si `P_ACEPTAR_DECLARADO = SI` |
| 14 | Cobranza | Sin indicador de cobro (no hay fuente bancaria) |
| 15 | Frecuencia | IMPORTRANGE recalcula solo; cortes mensuales manuales con el menú |

## 6. Operación y cierre mensual

1. Resolver `COLA_LPG` (decisiones en `DECISIONES_LPG`) y `COLA_ENTREGAS`.
2. Registrar en `EVENTOS_CONTRATO` las fijaciones, anulaciones y reprogramaciones autorizadas.
3. *Macondo > Incorporar contratos nuevos de CEREALES* (con el maestro congelado).
4. Actualizar `P_FECHA_CORTE`; *Macondo > Guardar corte de proyección*.
5. Verificar `PRUEBAS` (todo en PASA) y `CONTROL_ADMI`.

Respaldo y reversión: Google Sheets guarda el historial de versiones; las decisiones no se borran (se marcan
`REVERTIDA`); los cortes quedan en `HIST_PROYECCION`; la bitácora en `AUDITORIA`. No discontinuar
`CONTRATOS 2026 MACONDO` ni `INFO_CONTRATOS` hasta conciliar al menos un cierre completo.

## 7. Código

- `src/afip_arca_sync/integracion_contratos/motor.py`: reglas (réplica de las fórmulas) con tests.
- `semillas.py`: alias, contrapartes y granos iniciales desde las exportaciones.
- `libro.py`: definición del libro (hojas, columnas, fórmulas). `instalador.py` la convierte en `Instalador.gs`.
- `diagnostico.py`: cifras de la sección 2 y 4.
