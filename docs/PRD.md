# PRD (Product Requirements Document) — MVP v0.1

## 1. Visión del Producto y Propuesta de Valor

Construir una plataforma web asistida por un enjambre de agentes de IA (*agent swarm*) que guíe a propietarios, promotores, gestores y técnicos colaboradores en la agregación documental, preparación técnica y tramitación guiada de **Certificados de Eficiencia Energética (CEE)** para cualquier familia de edificación, arrancando con motor normativo y operativo específico para **Cataluña (ICAEN)** y reglas particularizadas para el municipio de **Barcelona**, con arquitectura modular extensible a cualquier Comunidad Autónoma y municipio.

**Diferenciador clave:** a diferencia de los formularios estáticos o los portales de presupuestos genéricos, el sistema mantiene un expediente vivo y estructurado por inmueble que cruza automáticamente la familia de edificación, la normativa estatal, las reglas autonómicas (ICAEN) y los condicionantes municipales (Barcelona), alertando de inconsistencias documentales antes de tramitar.

## 2. Usuarios Objetivo y Personas

- **Propietario / Arrendador / Vendedor:** necesita saber si aplica el CEE, estimar coste y plazos, subir documentos básicos (Catastro, escrituras, facturas, fotos de equipos), coordinar visita y obtener etiqueta + justificante de registro.
- **Promotor / Gestor Inmobiliario / Administrador de Fincas:** gestiona múltiples expedientes (viviendas, locales, reformas, edificios con ITE o bloques) y necesita trazabilidad de estados, control de vencimientos/tasas y validación de coherencia documental.
- **Técnico Competente Colaborador (*Human-in-the-Loop*):** recibe el expediente pre-estructurado y pre-calculado, ejecuta/valida la inspección presencial, firma electrónicamente con su certificado habilitado y supervisa el registro oficial.

## 3. Alcance del MVP (v0.1)

### In-Scope (MVP)
- **Interfaz web split-view:**
  - **Panel izquierdo (Explorador de Expedientes):** listado de expedientes activos/históricos; al seleccionar uno, muestra fases de tramitación, estado actual del proceso, checklist y visor de documentación asociada y alertas normativas/de coherencia.
  - **Panel principal (Chat Conversacional Multimodal):** interacción en lenguaje natural con subida de archivos (PDF, imágenes, facturas, planos, XML) y respuestas estructuradas con acciones rápidas.
- **Cobertura funcional completa en Cataluña + particularidades de Barcelona:** soporte para las 6 familias de edificación:
  - **A:** Vivienda existente en venta/alquiler
  - **B:** Obra nueva
  - **C:** Reforma/ampliación mayor
  - **D:** Edificios públicos >250 m²
  - **E:** Edificios privados de pública concurrencia >500 m²
  - **F:** Edificios sujetos a ITE/equivalente
- **Reglas específicas de Barcelona (v0.1):** detección de supuestos vinculados a trámites municipales (obras/licencias/comunicaciones previas, ITE y catalogación patrimonial/urbanística) y recordatorios de documentación complementaria habitual en operaciones inmobiliarias en Cataluña (como cédula de habitabilidad o certificado de amianto en inmuebles anteriores a 2002 cuando aplique).
- **Orquestación multi-agente con *human-in-the-loop*:** preparación automatizada del expediente, cálculo/borrador técnico, checklist de tasa/registro ICAEN y flujo de aprobación/firma/registro por técnico competente.

### Out-of-Scope (MVP v0.1)
- Firma electrónica legal automática en nombre del técnico sin intervención/autenticación del profesional habilitado.
- Pago directo automatizado sin confirmación explícita del usuario/técnico en pasarelas administrativas externas.
- Cobertura plena de las 17 Comunidades Autónomas y 8.131 municipios desde el día 1 (solo se habilita la capa de extensión configurada con Cataluña y Barcelona más un stub de plantilla para otras CC. AA.).

## 4. Requisitos Funcionales y de UX

### RF-01 · Interfaz Web Conversacional + Panel de Expedientes
- El usuario puede crear un nuevo expediente desde el chat o desde el panel izquierdo.
- Cada entrada del panel izquierdo muestra: nombre/dirección del expediente, familia detectada, CC. AA. / Municipio, badge de estado actual (p. ej., `Recopilación documental`, `Pendiente visita/revisión técnica`, `Listo para registro`, `En tramitación ICAEN`, `Registrado / Etiqueta emitida`, `Requiere subsanación`) y progreso de fases.
- Al abrir un expediente en el panel izquierdo se despliegan tres pestañas o bloques:
  1. **Fases y Estado:** línea de tiempo de etapas, bloqueos activos y siguiente acción requerida.
  2. **Documentación:** documentos subidos, campos extraídos, estado de validación (`Válido`, `Incompleto`, `Inconsistente`, `Pendiente`) y visor/descarga.
  3. **Normativa y Casuística:** reglas aplicables (estatal + autonómica + municipal) y checklist de casuística de tramitación (titularidad, Catastro, XML/PDF, tasa, objeto registral).

### RF-02 · Clasificación de Familia y Determinación Normativa
- El sistema identifica automáticamente la familia de edificación (A–F) y el disparador (venta, alquiler, obra nueva, reforma, ITE, uso público/concurrencia) a partir de las respuestas del usuario y los documentos aportados.
- Aplica el motor de reglas correspondiente a Cataluña y Barcelona, señalando requisitos específicos, plazos y tasas orientativas/aplicables.

### RF-03 · Ingesta Documental Inteligente y Validación de Coherencia
- Extrae datos clave de escrituras/notas simples, referencia catastral, planos, facturas eléctricas/gas/climatización, fichas técnicas de equipos y fotografías.
- Verifica contradicciones (p. ej., superficie útil distinta entre Catastro, plano y declaración; año de construcción incompatible con el sistema constructivo declarado; falta de justificante o datos de titularidad).

### RF-04 · Preparación de Expediente y Flujo Human-in-the-Loop para Tramitación
- Genera un resumen técnico del expediente y los parámetros/borradores necesarios para el cálculo con programas reconocidos y la preparación del paquete de registro.
- Soporta la casuística de tramitación: verificación de legitimación/representación, consistencia XML–PDF, gestión de tasa autonómica, selección del tipo de objeto (unidad vs. edificio/ampliación) y registro de incidencias/subsanaciones post-envío.

## 5. Diseño del Enjambre de Agentes (*Agent Swarm*)

El sistema se organiza como un enjambre coordinado sobre un estado compartido del expediente (**Case State Store**), gobernado por un Agente Orquestador / Supervisor con puntos de control (*checkpoints*) explícitos para *human-in-the-loop*:

| Agente | Rol y Responsabilidad | Entradas | Salidas hacia el Estado del Expediente |
|---|---|---|---|
| **1. CaseOrchestratorAgent** | Coordina el turno conversacional, decide el siguiente agente a invocar, mantiene la máquina de estados del expediente y enruta preguntas o bloqueos al usuario/técnico. | Mensaje de chat, evento de subida de archivo, estado actual del expediente | Actualización de fase, siguiente pregunta/acción, tareas delegadas |
| **2. JurisdictionPolicyAgent** | Resuelve la normativa aplicable según CC. AA. (Cataluña), Municipio (Barcelona), Familia (A–F) y finalidad; determina obligatoriedad, plazos, tasas y requisitos municipales. | Ubicación, familia, motivo del trámite, características del inmueble | Reglas activas, checklist de requisitos, alertas municipales/autonómicas |
| **3. DocumentIntakeAgent** | Clasifica archivos adjuntos, ejecuta OCR/visión multimodal sobre escrituras, planos, facturas y placas de equipos, y normaliza campos estructurados. | Archivos PDF/imagen/XML, fotos de instalaciones | Campos extraídos con nivel de confianza, inventario documental |
| **4. ConsistencyAuditorAgent** | Cruza datos entre fuentes (Catastro, planos, facturas, chat) y detecta faltas, ambigüedades o discrepancias normativas y de casuística registral. | Campos extraídos, reglas normativas, estado de casuística | Lista de incidencias/contradicciones, requisitos de aclaración |
| **5. TechnicalCalcAgent** | Estructura los parámetros de envolvente e instalaciones por familia, prepara datos para simulación energética y propone medidas de mejora coherentes y justificadas. | Datos validados del inmueble, normativa técnica | Borrador de parámetros técnicos, propuesta de medidas de mejora |
| **6. FilingCasuistryAgent** | Prepara el paquete de registro conforme a la sede autonómica (p. ej., ICAEN) y revisa la casuística previa al envío (representación, tasa, XML–PDF, objeto, subsanaciones) y el seguimiento del estado. | Expediente validado, datos de firma/tasa, respuesta de registro | Checklist de envío, borrador de expediente/subsanación, estado de trámite |

### Reglas de Coordinación del Enjambre
- **Pizarra compartida (Shared Case JSON):** ningún agente sobrescribe datos validados sin registrar origen, fecha y confianza; los conflictos pasan al `ConsistencyAuditorAgent`.
- **Guardarraíl legal y de integridad:** el `FilingCasuistryAgent` bloquea el paso a `Listo para registro` si faltan datos obligatorios de la familia, si hay contradicciones críticas sin resolver o si falta la validación/firma del técnico competente.

## 6. Arquitectura Extensible (Cataluña / Barcelona → Cualquier CC. AA. y Municipio)

- **Núcleo Agéntico Agnóstico (`core/swarm`):** orquestador, auditoría de coherencia, motor de extracción documental y flujo de estados del expediente.
- **Registro de Políticas Normativas (`packs/regulatory/{ccaa}/{municipio}`):** archivos estructurados (JSON/YAML + reglas) que parametrizan requisitos documentales por familia (A–F), tasas/bonificaciones/exenciones y plazos autonómicos, y particularidades municipales.
- **Adaptadores de Sede y Tramitación (`connectors/filing/{ccaa}`):** módulos intercambiables por Comunidad Autónoma (`es-ct-icaen` + interfaz `FilingConnector` + stub genérico).
- **Esquema Canónico de Expediente (`schemas/expediente.v1.json`):** modelo único que unifica datos del inmueble, familia, documentos, auditoría, cálculo y tramitación independientemente de la región.

## 7. Plan de Construcción

1. **Definir modelo de datos y contratos:** crear el esquema canónico del expediente (`Expediente`, `Documento`, `FaseTramite`, `HallazgoAuditoria`, `ReglaTerritorial`) y los schemas de salida de cada agente.
2. **Construir el Policy Pack inicial (`ES-CT` + `ES-CT-BCN`):** codificar reglas para las 6 familias, tasas/procedimiento de referencia del ICAEN en Cataluña y particularidades de Barcelona.
3. **Implementar el Swarm y la máquina de estados:** desarrollar los 6 agentes con trazabilidad de pasos y puntos de pausa para *human-in-the-loop* (revisión técnica y firma/envío).
4. **Desarrollar la UI Split-View:** construir el chat conversacional a la derecha y el panel de expedientes a la izquierda con actualización en tiempo real del estado, fases y documentación.
5. **Probar con casos de prueba end-to-end:** validar al menos un escenario por familia (piso en alquiler en Barcelona, obra nueva, reforma mayor, edificio público >250 m², local pública concurrencia >500 m², edificio con ITE) incluyendo contradicciones documentales y subsanación.

## 8. Métricas de Éxito del MVP (KPIs)

- **Tasa de completitud documental sin reproceso:** porcentaje de expedientes que alcanzan "Listo para revisión técnica" con todos los campos requeridos para su familia y territorio.
- **Detección temprana de inconsistencias:** porcentaje de discrepancias (superficie, referencia catastral, datos de equipos o titularidad) detectadas antes de preparar el envío.
- **Tiempo de preparación de expediente:** reducción del tiempo invertido en clasificar documentos, extraer datos y ordenar la casuística frente a un flujo manual.
- **Tasa de éxito de validación previa al registro:** porcentaje de paquetes revisados por el técnico que superan las comprobaciones formales del flujo sin rechazo por formato o datos incompletos.
