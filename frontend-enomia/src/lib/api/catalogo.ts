import type { Campo, Fase, FaseId, Requisito } from "./types";

export const FASES: Fase[] = [
  { id: 1, nombre: "Alta expediente", descripcion: "Identificación del inmueble y encargo" },
  { id: 2, nombre: "Documentación", descripcion: "Planos, escrituras, facturas y fotografías" },
  { id: 3, nombre: "Toma de datos", descripcion: "Visita, envolvente e instalaciones" },
  { id: 4, nombre: "Cálculo y revisión", descripcion: "Simulación energética y mejoras" },
  { id: 5, nombre: "Emisión y registro", descripcion: "Firma, registro autonómico y entrega" },
];

export const COMUNIDADES: Record<string, string> = {
  "Comunidad de Madrid": "Registro de Certificados Energéticos de la Comunidad de Madrid",
  Cataluña: "Registre de certificats d'eficiència energètica (ICAEN)",
  Andalucía: "Registro Andaluz de Certificados Energéticos",
  "Comunitat Valenciana": "Registro de Certificación Energética de Edificios (IVACE)",
  "País Vasco": "Registro de Certificados de Eficiencia Energética de Euskadi (EVE)",
  Aragón: "Registro de Certificados de Eficiencia Energética de Aragón",
};

export const registroDe = (comunidad: string) =>
  COMUNIDADES[comunidad] ?? "Registro autonómico de certificados energéticos";

interface PlantillaReq extends Omit<Requisito, "cumplido" | "norma"> {
  norma: (c: string) => string;
  campos: Omit<Campo, "fase">[];
  pregunta?: string;
  opciones?: string[];
}

export const PLANTILLA: PlantillaReq[] = [
  { id: "catastro", fase: 1, tipo: "auto", label: "Identificación catastral del inmueble", norma: () => "RD 390/2021, art. 6",
    campos: [{ clave: "refcat", label: "Referencia catastral", valor: "9872023VH5797S0001WX" }, { clave: "superficie", label: "Superficie útil", valor: "96,4 m²" }, { clave: "anio", label: "Año de construcción", valor: "1978" }] },
  { id: "uso", fase: 1, tipo: "pregunta", label: "Uso y motivo del certificado", norma: () => "RD 390/2021, art. 3",
    pregunta: "¿Cuál es el motivo del certificado?", opciones: ["Venta", "Alquiler", "Rehabilitación / ayudas", "Edificio nuevo"],
    campos: [{ clave: "motivo", label: "Motivo" }] },
  { id: "tecnico", fase: 1, tipo: "auto", label: "Técnico competente asignado", norma: () => "RD 390/2021, art. 8",
    campos: [{ clave: "colegiado", label: "Técnico firmante", valor: "Laura Méndez · COAM 18.442" }] },
  { id: "planos", fase: 2, tipo: "documento", label: "Planos de planta y alzados", norma: () => "CTE DB-HE, Anejo",
    campos: [{ clave: "orientacion", label: "Orientación principal", valor: "Sur-Este" }, { clave: "altura", label: "Altura libre", valor: "2,60 m" }] },
  { id: "escritura", fase: 2, tipo: "documento", label: "Nota simple o escritura", norma: () => "RD 390/2021, art. 6",
    campos: [{ clave: "titular", label: "Titular", valor: "Inversiones Retiro S.L." }] },
  { id: "facturas", fase: 2, tipo: "documento", label: "Facturas de suministros (12 meses)", norma: () => "Procedimiento reconocido CE3X",
    campos: [{ clave: "consumoReal", label: "Consumo real anual", valor: "8.940 kWh" }] },
  { id: "fotos", fase: 2, tipo: "documento", label: "Reportaje fotográfico", norma: (c) => `Requisito de registro · ${c}`,
    campos: [{ clave: "fotos", label: "Fotografías", valor: "Fachada, carpinterías, caldera" }] },
  { id: "visita", fase: 3, tipo: "pregunta", label: "Visita de inspección realizada", norma: () => "RD 390/2021, art. 6.3",
    pregunta: "La normativa exige visita presencial. ¿Se ha realizado?", opciones: ["Sí, hoy", "Sí, esta semana", "Programar visita"],
    campos: [{ clave: "visita", label: "Visita" }] },
  { id: "fachada", fase: 3, tipo: "pregunta", label: "Envolvente térmica definida", norma: () => "CTE DB-HE1",
    pregunta: "He detectado fachada de ladrillo en las fotos. ¿Tiene aislamiento en cámara?", opciones: ["Sin aislamiento", "Aislamiento < 3 cm", "Aislamiento ≥ 3 cm", "No se conoce"],
    campos: [{ clave: "fachada", label: "Fachada" }] },
  { id: "calefaccion", fase: 3, tipo: "pregunta", label: "Instalaciones térmicas", norma: () => "RITE",
    pregunta: "¿Qué sistema de calefacción y ACS tiene la vivienda?", opciones: ["Caldera gas natural", "Bomba de calor aerotermia", "Radiadores eléctricos", "Calefacción central"],
    campos: [{ clave: "calefaccion", label: "Calefacción / ACS" }] },
  { id: "calculo", fase: 4, tipo: "auto", label: "Cálculo con procedimiento reconocido", norma: () => "Documento reconocido CE3X v2.3",
    campos: [{ clave: "calificacion", label: "Calificación emisiones", valor: "E" }, { clave: "consumoEP", label: "Energía primaria no renovable", valor: "182,6 kWh/m²·año" }] },
  { id: "mejoras", fase: 4, tipo: "auto", label: "Medidas de mejora propuestas", norma: () => "RD 390/2021, Anexo III",
    campos: [{ clave: "mejoras", label: "Mejoras", valor: "SATE 6 cm · Aerotermia · Ventanas PVC" }] },
  { id: "revision", fase: 4, tipo: "pregunta", label: "Revisión del técnico", norma: () => "RD 390/2021, art. 8",
    pregunta: "Resultado: calificación **E** (182,6 kWh/m²·año). ¿Validas el cálculo y las mejoras propuestas?", opciones: ["Validar", "Revisar envolvente", "Revisar instalaciones"],
    campos: [{ clave: "revision", label: "Revisión" }] },
  { id: "firma", fase: 5, tipo: "pregunta", label: "Firma electrónica del técnico", norma: () => "Ley 6/2020 de servicios de confianza",
    pregunta: "El certificado está listo. ¿Firmo con tu certificado digital?", opciones: ["Firmar ahora", "Revisar documento antes"],
    campos: [{ clave: "firma", label: "Firma" }] },
  { id: "registro", fase: 5, tipo: "auto", label: "Presentación en registro autonómico", norma: (c) => registroDe(c),
    campos: [{ clave: "nregistro", label: "Nº de registro", valor: "CEE-2026-0481277" }] },
  { id: "entrega", fase: 5, tipo: "auto", label: "Etiqueta y entrega al cliente", norma: () => "RD 390/2021, art. 14",
    campos: [{ clave: "entrega", label: "Entrega", valor: "Enviado a cliente" }] },
];

export const plantillaDe = (id: string) => PLANTILLA.find((p) => p.id === id);

export const TAREAS_AUTO: Record<string, { titulo: string; pasos: string[] }> = {
  catastro: { titulo: "Consultando la Sede Electrónica del Catastro", pasos: ["Normalizar dirección", "Consultar referencia catastral", "Obtener superficie y año"] },
  tecnico: { titulo: "Asignando técnico competente", pasos: ["Verificar habilitación profesional", "Asignar responsable del expediente"] },
  calculo: { titulo: "Ejecutando cálculo energético", pasos: ["Generar modelo geométrico", "Asignar transmitancias por defecto", "Simular demanda y consumo", "Obtener calificación"] },
  mejoras: { titulo: "Proponiendo medidas de mejora", pasos: ["Evaluar envolvente", "Evaluar instalaciones", "Estimar ahorro y coste"] },
  registro: { titulo: "Presentando en el registro autonómico", pasos: ["Generar XML oficial", "Validar esquema del registro", "Presentar y obtener justificante"] },
  entrega: { titulo: "Preparando entrega", pasos: ["Generar etiqueta energética", "Enviar documentación al cliente"] },
};

export const FASE_IDS: FaseId[] = [1, 2, 3, 4, 5];
