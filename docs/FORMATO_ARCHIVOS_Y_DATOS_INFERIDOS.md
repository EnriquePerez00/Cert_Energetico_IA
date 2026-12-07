# Catálogo Interno de Formatos Soportados y Datos Inferidos (`Cert_Energetico_IA`)

Este documento detalla todos los tipos de archivo que admite la plataforma en el pipeline de ingesta (`DocumentIntakeAgent` + `MultimodalExtractorTool` + `CadBimExtractorTool`), el motor de análisis utilizado (determinista `$0` vs. VLM/LLM multimodal), los datos que se infieren de cada formato, las fases del expediente donde se utilizan y las reglas de auditoría cruzada aplicadas.

---

## 1. Arquitectura de Ingesta y Enrutamiento

```
Archivo subido ──▶ DocumentVaultTool (SHA-256 + almacenamiento local)
                        │
                        ▼
               DocumentClassifierTool (Etapa A.1: clasificación semántica)
                        │
         ┌──────────────┴───────────────────────────────┐
         ▼                                              ▼
  Ruta Determinista ($0)                     Ruta VLM / LLM Multimodal
  - CAD/BIM: .ifc, .dxf, .dwg, .bc3, .gml    - Imágenes: .jpg/.jpeg/.png/.webp/.heic
  - Oficial CEE: .xml, .ejf                  - PDFs con planos/imágenes/escaneados (.pdf)
  - Hojas de cálculo: .xlsx (XML tabular)    - Enriquecimiento semántico de tablas .xlsx
  - Texto estructurado: .txt, .json
         │                                              │
         └──────────────┬───────────────────────────────┘
                        ▼
               CaseStateMapperTool (Etapa D: 4 bloques + zonas_termicas + cerramientos + equipos)
                        │
                        ▼
               ConsistencyAuditorAgent (Fase 3: cruces Catastro, CTE DB-HE1, alcance unidad/edificio)
```

> **Protección frente a falsos positivos binarios:** los archivos binarios no textuales (`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.pdf` binarios `%PDF-`, `.dwg`, `.zip`, `.xls`, `.docx`) **nunca** se someten a regex sobre bytes crudos; se analizan exclusivamente mediante su parser nativo o mediante el modelo VLM/LLM multimodal.

---

## 2. Matriz de Formatos Soportados y Datos Inferidos

### 2.1. Archivos de Arquitectura, Ingeniería y Catastro (CAD / BIM / Mediciones / GIS)

| Formato | Origen habitual | Motor de análisis | Principales datos y metadatos inferidos | Bloques / Fases CEE |
| :--- | :--- | :--- | :--- | :--- |
| **`.ifc`** (IFC2x3 / IFC4 STEP-21) | Revit, Archicad, CYPE Architecture, Allplan | Parser nativo STEP-21 (`CadBimExtractorTool`) `$0` (hook opcional `ifcopenshell`) | • `IfcPostalAddress` / `IfcSite`: dirección, CP, municipio, coordenadas lat/lon.<br>• `IfcBuildingStorey` / `IfcZone`: `plantas_sobre_rasante`, `numero_viviendas`, `objeto_registral` (`edificio` vs `unidad`).<br>• `IfcSpace`: `zonas_termicas` (superficie útil acondicionada excluyendo terrazas/garajes, `altura_libre_m`).<br>• `IfcDirection` (`TrueNorth`): orientación principal.<br>• `IfcWall`/`IfcRoof`/`IfcWindow` + `Pset_*`: `cerramientos` con transmitancia $U$ (`ThermalTransmittance`) y factor solar $g$.<br>• `IfcBoiler`/`IfcHeatPump`/`IfcUnitaryEquipment`: `equipos_termicos` y sistemas HVAC/ACS. | **B1, B2, B3, B4** · **F1, F2, F3** (puente CE3X / HULC / CYPETHERM) |
| **`.dxf`** (AutoCAD ASCII) | AutoCAD, BricsCAD, DraftSight | Parser nativo DXF (`CadBimExtractorTool`) `$0` (hook opcional `ezdxf`) | • `$INSUNITS`: escala automática a metros.<br>• `LWPOLYLINE` cerradas por capa: `zonas_termicas` y `superficie_util_m2` (cálculo exacto de área por fórmula de Shoelace, filtrando terrazas/no habitables).<br>• `INSERT`: flecha de Norte (`orientacion`) y conteo de bloques de ventana (`cerramientos`).<br>• `TEXT` / `MTEXT` / `ATTRIB` (cajetín y cotas): proyecto, municipio, altura libre, motivo de trámite. | **B1, B2, B3** · **F2, F3** |
| **`.dwg`** (AutoCAD binario) | AutoCAD | Detección de versión `AC10xx` + conversión headless a `.dxf` si existe `ODAFileConverter` o `dwg2dxf` (LibreDWG) | • Si hay conversor local: mismos datos completos que `.dxf`.<br>• Sin conversor local: se almacena como adjunto válido en ICAEN y se informa al usuario de exportar a `.dxf`, `.ifc` o `.pdf` para extracción geométrica automática (sin falsos positivos). | **B2, B3** · **F2, F3, F5** |
| **`.bc3`** (FIEBDC-3) | Presto, Arquímedes (CYPE), TCQ | Parser nativo FIEBDC-3 (`~C`, `~T`, `~M`) `$0` | • Partidas de fachada, cubierta y carpintería: `cerramientos` con `transmitancia_u_w_m2k`, `factor_solar_g`, `espesor_aislamiento_mm` y material.<br>• Partidas de climatización/ACS: `equipos_termicos` (aerotermia, bomba de calor, caldera, potencia en kW, `cop_scop`, `eer_seer`).<br>• Alcance de obra (`obra_nueva` vs `reforma`). | **B3, B4** · **F1, F2, F3** (validación CTE DB-HE1/HE4) |
| **`.gml`** (INSPIRE Catastro) | Sede Electrónica del Catastro | Parser XML INSPIRE (`CadBimExtractorTool`) `$0` | • `referencia_catastral` (20 chars), `plantas_sobre_rasante`, `numero_viviendas`, `objeto_registral` (`edificio`), `uso_principal`, `anio_construccion` y `superficie_construida_m2`. | **B1, B2** · **F1, F2, MOD-11** |

---

### 2.2. Documentos PDF (incluyendo PDFs con imágenes, planos y escaneos) — VLM / LLM

| Formato / Caso | Ejemplos habituales | Motor de análisis | Principales datos inferidos | Bloques / Fases CEE |
| :--- | :--- | :--- | :--- | :--- |
| **`.pdf` con planos, croquis o imágenes incrustadas** | Planos de distribución en PDF, memorias de proyecto con alzados/secciones, fichas técnicas escaneadas | **VLM / LLM Multimodal** (`gemini-3.8-flash` vía `extract_document_json`, enviando el PDF completo como documento multimodal) | • Superficie útil y construida (cuadro de superficies), distribución y estancias.<br>• Escala, orientación (brújula de Norte), cotas de altura libre, época constructiva.<br>• Secciones constructivas (espesor de cámara/aislamiento, tipo de carpintería y vidrio). | **B1, B2, B3** · **F2, F3** |
| **`.pdf` administrativos escaneados o digitales** | Recibo de IBI, Nota Simple Registral, Escritura, Ficha Catastral, Cédula de Habitabilidad, Informe ITE, Licencia/Assabentat, Justificante de tasa ICAEN | Híbrido: texto estructurado `$0` (si es PDF textual) + **VLM / LLM Multimodal** (si es PDF escaneado / imagen) | • `referencia_catastral`, `direccion`, `escalera_piso_puerta`, `municipio`, `titular_nombre`, `titular_nif`.<br>• `anio_construccion`, `superficie_construida_m2`, `superficie_util_m2`.<br>• Estado de representación/titularidad, pago de tasa ICAEN (`fee_status = pagada`) y vigencia de cédula/ITE. | **B1, B2** · **F1, F2, F4, F5** |
| **`.pdf` de CEE firmado (`PDF_CEE`)** | Certificado generado por CE3X / HULC / CYPETHERM | Verificador PAdES (`pades_verifier.py`) + extracción de calificación/datos | • Verificación de firma electrónica PAdES del técnico competente, consistencia calificación/superficie frente al XML MITECO. | **F4, F5** (Registro ICAEN) |

---

### 2.3. Imágenes Generales y Fotografía Técnica — VLM / LLM

| Formato / Tipo | Ejemplos habituales | Motor de análisis | Principales datos inferidos | Bloques / Fases CEE |
| :--- | :--- | :--- | :--- | :--- |
| **`.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`, `.heif` — Planos y croquis** | Foto o escaneo de plano de vivienda (`plano_piso_BCN.jpeg`), croquis acotado a mano | **VLM / LLM Multimodal** (`gemini-3.8-flash`) | • `superficie_util_m2`, número de estancias, orientación (brújula), `anio_construccion` / década, `municipio`, `posicion_en_bloque`. | **B1, B2** · **F2, F3** |
| **Imágenes de placas de características (`foto_placa_caldera_acs`, `foto_placa_clima`)** | Pegatina metálica de caldera, termo eléctrico, split, bomba de calor o unidad exterior | **VLM / LLM Multimodal** con prompt especializado | • `EquipoTermico`: `tipo_equipo`, `servicio`, `marca`, `modelo`, `potencia_nominal_kw`, `combustible`, `tecnologia` (condensación, inverter, atmosférica), `anio_instalacion`.<br>• `sistema_acs`, `sistema_calefaccion`, `sistema_refrigeracion`. | **B4** · **F2, F3** |
| **Imágenes de envolvente y espacios (`foto_ventana_envolvente`, `foto_fachada_salon`)** | Foto de carpintería/vidrio, caja de persiana, fachada exterior o vista general del salón | **VLM / LLM Multimodal** con prompt especializado | • `tipo_ventanas` (`madera`, `aluminio_sin_rpt`, `aluminio_con_rpt`, `pvc`), `tipo_vidrio` (`simple`, `doble_climalit`, `doble_bajo_emisivo`, `triple`), `protecciones_solares` (`persianas_con_cajon`, `toldos`, etc.).<br>• `sistema_constructivo`, estimación de `altura_libre_m` y `posicion_en_bloque`. | **B2, B3** · **F2, F3** |
| **Imágenes generales de documentación** | Foto hecha con el móvil de un recibo IBI, factura eléctrica/gas o nota simple | **VLM / LLM Multimodal** | • Mismos campos que su equivalente en PDF (RC, titular, dirección, consumo/suministro, motivo del trámite). | **B1, B2, B4** · **F1, F2** |

---

### 2.4. Hojas de Cálculo y Archivos Oficiales de Cálculo Energético

| Formato | Ejemplos habituales | Motor de análisis | Principales datos inferidos | Bloques / Fases CEE |
| :--- | :--- | :--- | :--- | :--- |
| **`.xlsx`** (Excel) | Inventarios de equipamiento eléctrico/clima (`Equipamiento_Piso_110m2_Barcelona.xlsx`), cuadros de superficies | Parser nativo XML/ZIP `$0` + **LLM textual** (`extract_document_json` sobre texto tabular) | • `superficie_util_m2`, `municipio`, `equipos_termicos` (ej. conductos Mitsubishi Electric, inverter R32, potencias), `sistema_refrigeracion`, `potencia_iluminacion_w_m2`, referencia eléctrica para **MOD-04 (CIE)**. Archivo auxiliar: no bloquea la sede ICAEN. | **B2, B4, MOD-04** · **F2, F3** |
| **`.xml` / `.ejf`** (XML MITECO CEE) | Salida oficial de CE3X, HULC, CERMA, CYPETHERM | Parser XML determinista `$0` (`parse_xml_cee`) + validador XSD | • `referencia_catastral`, `superficie_util_m2`, `superficie_construida_m2`, `anio_construccion`, `altura_libre_m`, zona climática, calificación (`A`–`G`), energía primaria, emisiones CO₂, demandas, fecha de visita y número de medidas de mejora. | **B1–B4** · **F2, F3, F4, F5** |
| **`.txt` / `.json`** | Volcados estructurados de Catastro (`catastro_sede_*.json`), notas técnicas | Parser determinista `$0` | • Cualquier campo de los 4 bloques con trazabilidad (`provenance`). | **B1–B4** · **F2** |

---

## 3. Soporte para Viviendas Complejas y Edificios Enteros (Fase 2)

- **Modelo de datos (`InmuebleData` en [expediente.py](file:///Users/I764690/Code_personal/Cert_Energetico_IA/core/models/expediente.py)):**
  - `zonas_termicas: list[ZonaTermica]` — almacena cada estancia, zona térmica o unidad habitacional con su superficie útil, altura libre, referencia catastral individual y flag `acondicionada`.
  - `cerramientos: list[CerramientoEnvolvente]` — desglose de fachadas, cubiertas, suelos y huecos con orientación, superficie, transmitancia $U$ (`transmitancia_u_w_m2k`), factor solar $g$, espesor de aislamiento y material.
  - `numero_viviendas` y `objeto_registral` (`unidad` vs `edificio`).
- **Selección automática de motor (`TechnicalCalcAgent` en [technical_calc.py](file:///Users/I764690/Code_personal/Cert_Energetico_IA/core/swarm/technical_calc.py)):**
  - Si existen `cerramientos` con $U$ medida (desde IFC/BC3), calcula automáticamente las transmitancias ponderadas por área (`u_fachada`, `u_cubierta`, `u_suelo`, `u_huecos`, `factor_solar_huecos`) en lugar de usar valores por defecto por año.
  - Para edificios enteros multivivienda o promociones de obra nueva (`objeto_registral == "edificio"`, `numero_viviendas > 1`, `BLOQUE_VIVIENDAS_PLURIFAMILIAR`) selecciona el puente **`HULC / CYPETHERM HE Plus (puente MITECO XML)`**; para terciario grande / obra nueva terciaria selecciona **`CYPETHERM HE Plus`**; para vivienda existente mantiene **`CE3X v3.2`**.

---

## 4. Auditoría Cruzada Automática CAD/BIM (Fase 3)

Implementada en `ConsistencyAuditorAgent` ([consistency_auditor.py](file:///Users/I764690/Code_personal/Cert_Energetico_IA/core/swarm/consistency_auditor.py)):

1. **`AUD-CAD-BIM-SURF-DIFF` (Advertencia):** compara la suma de áreas acondicionadas de `zonas_termicas` (IFC/DXF) frente a `superficie_util_m2` del expediente y alerta si la desviación supera el 5 %.
2. **`AUD-CTE-HE1-U-LIMIT` (Crítico):** en obra nueva (`Familia B`) o reforma de envolvente >25 % (`Familia C`), comprueba cada cerramiento extraído de IFC/BC3 frente a los límites de transmitancia del **CTE DB-HE1 (Tabla 3.1.1.a)** (ej. Zona C2: fachada ≤ 0,49, cubierta ≤ 0,40, suelo ≤ 0,65, huecos ≤ 2,10 W/m²K).
3. **`AUD-BUILDING-MULTIUNIT-SCOPE` (Advertencia):** alerta si el archivo CAD/BIM contiene un edificio multivivienda (`numero_viviendas > 1` o ≥ 10 zonas) mientras el expediente figura como `objeto_registral = "unidad"`, solicitando confirmación de alcance antes del cálculo y registro.
