// Implementación simulada del backend y del agente EnomIA (solo navegador, en memoria).
import { useSyncExternalStore } from "react";
import { PLANTILLA, TAREAS_AUTO, plantillaDe, registroDe } from "./catalogo";
import type { Calificacion, Campo, Expediente, OrigenDato, FaseId, Mensaje, Requisito, Usuario } from "./types";

export const USUARIOS: Usuario[] = [
  { 
    id: "u0", 
    nombre: "Enrique Pérez", 
    email: "test@enomia.com", 
    rol: "Administrador", 
    iniciales: "EP", 
    activos: 5,
    perfil: {
      nif: "39713652W",
      telefono: "677147932",
      numeroColegiado: "COAC-45821",
      tituloHabilitante: "Ing. Telecomunicaciones",
      emailFacturacion: "enrique.perez@example.com",
      facturaEmpresa: false,
      razonSocial: "",
      cif: "",
      domicilioSocial: "",
      codigoPostal: "",
      municipioFiscal: "",
      provinciaFiscal: "",
      iban: "",
      dir3OrganoGestor: "",
      dir3UnidadTramitadora: "",
      dir3OficinaContable: "",
    }
  },
  { 
    id: "u1", 
    nombre: "Laura Méndez", 
    email: "laura@arquitectura-mr.es", 
    rol: "Administrador", 
    iniciales: "LM", 
    activos: 4,
    perfil: {
      nif: "52847391X",
      telefono: "689234571",
      numeroColegiado: "COAC-32156",
      tituloHabilitante: "Arquitecto",
      emailFacturacion: "laura@arquitectura-mr.es",
      facturaEmpresa: true,
      razonSocial: "Méndez & Ruiz Arquitectos S.L.",
      cif: "B-08456123",
      domicilioSocial: "Paseo de Gracia 42, 3ª planta",
      codigoPostal: "08007",
      municipioFiscal: "Barcelona",
      provinciaFiscal: "Barcelona",
      iban: "ES9121000418450200051332",
      dir3OrganoGestor: "EA0019451",
      dir3UnidadTramitadora: "EA0019451001",
      dir3OficinaContable: "EA0019451002",
    }
  },
  { 
    id: "u2", 
    nombre: "Javier Ortega", 
    email: "javier@arquitectura-mr.es", 
    rol: "Técnico certificador", 
    iniciales: "JO", 
    activos: 3,
    perfil: {
      nif: "71256843P",
      telefono: "654789234",
      numeroColegiado: "CGATE-78954",
      tituloHabilitante: "Ingeniero Técnico en Edificación",
      emailFacturacion: "javier@arquitectura-mr.es",
      facturaEmpresa: false,
      razonSocial: "",
      cif: "",
      domicilioSocial: "",
      codigoPostal: "",
      municipioFiscal: "",
      provinciaFiscal: "",
      iban: "ES6700810500123456789012",
      dir3OrganoGestor: "",
      dir3UnidadTramitadora: "",
      dir3OficinaContable: "",
    }
  },
  { 
    id: "u3", 
    nombre: "Marta Ruiz", 
    email: "marta@arquitectura-mr.es", 
    rol: "Técnico certificador", 
    iniciales: "MR", 
    activos: 2,
    perfil: {
      nif: "43829156L",
      telefono: "667512849",
      numeroColegiado: "COAC-91247",
      tituloHabilitante: "Arquitecto",
      emailFacturacion: "marta@arquitectura-mr.es",
      facturaEmpresa: false,
      razonSocial: "",
      cif: "",
      domicilioSocial: "",
      codigoPostal: "",
      municipioFiscal: "",
      provinciaFiscal: "",
      iban: "ES5000491500051234567890",
      dir3OrganoGestor: "",
      dir3UnidadTramitadora: "",
      dir3OficinaContable: "",
    }
  },
  { 
    id: "u4", 
    nombre: "Pablo Serrano", 
    email: "pablo@arquitectura-mr.es", 
    rol: "Colaborador", 
    iniciales: "PS", 
    activos: 0,
    perfil: {
      nif: "58739426M",
      telefono: "682147539",
      numeroColegiado: "COAC-15387",
      tituloHabilitante: "Técnico en Edificación",
      emailFacturacion: "pablo@arquitectura-mr.es",
      facturaEmpresa: false,
      razonSocial: "",
      cif: "",
      domicilioSocial: "",
      codigoPostal: "",
      municipioFiscal: "",
      provinciaFiscal: "",
      iban: "ES3020852053098415732846",
      dir3OrganoGestor: "",
      dir3UnidadTramitadora: "",
      dir3OficinaContable: "",
    }
  },
];
export const usuario = (id: string) => USUARIOS.find((u) => u.id === id);

let seq = 0;
const nid = (p: string) => `${p}-${++seq}`;
const ahora = () => new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });

function construir(base: {
  id: string; referencia: string; cliente: string; direccion: string; municipio: string; comunidad: string;
  tipo: Expediente["tipo"]; responsableId: string; fase: FaseId; finalizado?: boolean; calificacion?: Calificacion;
  creado: string; actualizado: string;
}): Expediente {
  const hecho = (r: { fase: FaseId }) => base.finalizado === true || r.fase < base.fase;
  const requisitos: Requisito[] = PLANTILLA.map((p) => ({
    id: p.id, fase: p.fase, label: p.label, tipo: p.tipo, norma: p.norma(base.comunidad), cumplido: hecho(p),
  }));
  const campos: Campo[] = PLANTILLA.flatMap((p) =>
    p.campos.map((c) => {
      const valor = c.valor ?? p.opciones?.[0];
      return hecho(p) && valor ? { ...c, fase: p.fase, valor, origen: origenDe(p.tipo, p.id) } : { clave: c.clave, label: c.label, fase: p.fase };
    }),
  );
  const exp: Expediente = {
    ...base,
    estado: base.finalizado ? "finalizado" : "en_curso",
    ...(base.calificacion ? { calificacion: base.calificacion, consumo: 182.6, emisiones: 36.1 } : {}),
    campos, requisitos,
    documentos: requisitos.filter((r) => r.tipo === "documento" && r.cumplido).map((r) => ({
      id: `${base.id}-${r.id}`, nombre: `${r.id}.pdf`, formato: "PDF", requisitoId: r.id, subido: base.creado,
    })),
    mensajes: [],
  };
  return exp;
}

function origenDe(tipo: Requisito["tipo"], id: string): OrigenDato {
  if (id === "catastro") return "catastro";
  if (tipo === "documento") return "documento";
  if (tipo === "auto") return "calculo";
  return "tecnico";
}

let expedientes: Expediente[] = [
  construir({ id: "EX-2026-0142", referencia: "C/ Ibiza 34, 3ºB", cliente: "Inversiones Retiro S.L.", direccion: "Calle de Ibiza 34, 3ºB", municipio: "Madrid", comunidad: "Comunidad de Madrid", tipo: "Vivienda", responsableId: "u1", fase: 2, creado: "02/12/2026", actualizado: "Hoy, 10:42" }),
  construir({ id: "EX-2026-0139", referencia: "Edificio Diagonal 412", cliente: "Comunidad de propietarios Diagonal 412", direccion: "Av. Diagonal 412", municipio: "Barcelona", comunidad: "Cataluña", tipo: "Edificio residencial", responsableId: "u2", fase: 3, creado: "28/11/2026", actualizado: "Hoy, 09:15" }),
  construir({ id: "EX-2026-0137", referencia: "Local Colón 18", cliente: "Farmacia Colón C.B.", direccion: "Calle Colón 18, bajo", municipio: "Valencia", comunidad: "Comunitat Valenciana", tipo: "Local terciario", responsableId: "u3", fase: 4, creado: "25/11/2026", actualizado: "Ayer" }),
  construir({ id: "EX-2026-0135", referencia: "Pza. Nueva 5, 1º", cliente: "María José Lara", direccion: "Plaza Nueva 5, 1º", municipio: "Sevilla", comunidad: "Andalucía", tipo: "Vivienda", responsableId: "u2", fase: 1, creado: "Hoy", actualizado: "Hoy, 08:30" }),
  construir({ id: "EX-2026-0131", referencia: "Gran Vía 61, 5ºD", cliente: "Bilbao Rent S.A.", direccion: "Gran Vía 61, 5ºD", municipio: "Bilbao", comunidad: "País Vasco", tipo: "Vivienda", responsableId: "u1", fase: 5, creado: "18/11/2026", actualizado: "01/12/2026" }),
  construir({ id: "EX-2026-0128", referencia: "Coso 94", cliente: "Promociones Ebro S.L.", direccion: "Calle Coso 94", municipio: "Zaragoza", comunidad: "Aragón", tipo: "Edificio residencial", responsableId: "u3", fase: 5, finalizado: true, calificacion: "C", creado: "10/11/2026", actualizado: "26/11/2026" }),
  construir({ id: "EX-2026-0122", referencia: "C/ Serrano 120, 2ºA", cliente: "Patrimonio Salamanca S.L.", direccion: "Calle Serrano 120, 2ºA", municipio: "Madrid", comunidad: "Comunidad de Madrid", tipo: "Vivienda", responsableId: "u1", fase: 5, finalizado: true, calificacion: "E", creado: "03/11/2026", actualizado: "20/11/2026" }),
  construir({ id: "EX-2026-0117", referencia: "Rambla Nova 22", cliente: "Hotel Tarraco", direccion: "Rambla Nova 22", municipio: "Tarragona", comunidad: "Cataluña", tipo: "Local terciario", responsableId: "u2", fase: 5, finalizado: true, calificacion: "B", creado: "28/10/2026", actualizado: "14/11/2026" }),
];

// Historial inicial del expediente de demostración
const demo = expedientes[0];
if (demo) {
  demo.mensajes = [
    { id: "m-0", autor: "agente", hora: "10:31", tipo: "texto", contenido: "Hola Laura. He abierto el expediente **EX-2026-0142** y he identificado el inmueble en el Catastro. La fase de **Alta** está completa." },
    { id: "m-1", autor: "agente", hora: "10:31", tipo: "fase", fase: 1, completada: true, avanzada: true },
    { id: "m-2", autor: "agente", hora: "10:32", tipo: "texto", contenido: "Para la fase de **Documentación** necesito:\n\n- Planos de planta y alzados (PDF, DWG o DXF)\n- Nota simple o escritura\n- Facturas de suministros de los últimos 12 meses\n- Reportaje fotográfico\n\nPuedes arrastrarlos aquí todos a la vez, en cualquier formato. Yo los clasifico." },
  ];
}

const listeners = new Set<() => void>();
const emit = () => {
  expedientes = [...expedientes];
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const escribiendo = new Set<string>();

export function useExpedientes() {
  return useSyncExternalStore(subscribe, () => expedientes, () => expedientes);
}
export function useExpediente(id: string) {
  const list = useExpedientes();
  return list.find((e) => e.id === id);
}
export function useEscribiendo(id: string) {
  useExpedientes();
  return escribiendo.has(id);
}

function mutar(id: string, fn: (e: Expediente) => Expediente) {
  expedientes = expedientes.map((e) => (e.id === id ? { ...fn(e), actualizado: `Hoy, ${ahora()}` } : e));
  emit();
}
function push(id: string, m: Mensaje) {
  mutar(id, (e) => ({ ...e, mensajes: [...e.mensajes, m] }));
}
const esperar = (ms: number) => new Promise((r) => setTimeout(r, ms));
const get = (id: string) => expedientes.find((e) => e.id === id);

async function decir(id: string, contenido: string) {
  escribiendo.add(id); emit();
  await esperar(700);
  escribiendo.delete(id);
  push(id, { id: nid("m"), autor: "agente", hora: ahora(), tipo: "texto", contenido });
}

function cumplir(id: string, reqId: string, valor?: string) {
  const p = plantillaDe(reqId);
  mutar(id, (e) => ({
    ...e,
    requisitos: e.requisitos.map((r) => (r.id === reqId ? { ...r, cumplido: true } : r)),
    campos: e.campos.map((c) => {
      const pc = p?.campos.find((x) => x.clave === c.clave);
      const v = pc?.valor ?? valor;
      return pc && v ? { ...c, valor: v, origen: origenDe(p?.tipo ?? "auto", reqId) } : c;
    }),
  }));
}

async function ejecutarTarea(id: string, reqId: string) {
  const t = TAREAS_AUTO[reqId];
  if (!t) return;
  const mid = nid("t");
  push(id, { id: mid, autor: "agente", hora: ahora(), tipo: "tareas", titulo: t.titulo, pasos: t.pasos.map((label) => ({ label, estado: "pendiente" })) });
  for (let i = 0; i < t.pasos.length; i++) {
    const set = (estado: "ejecutando" | "hecho") =>
      mutar(id, (e) => ({ ...e, mensajes: e.mensajes.map((m) => (m.id === mid && m.tipo === "tareas" ? { ...m, pasos: m.pasos.map((p, j) => (j === i ? { ...p, estado } : p)) } : m)) }));
    set("ejecutando");
    await esperar(650);
    set("hecho");
  }
  cumplir(id, reqId);
}

const procesando = new Set<string>();

/** Motor del agente: resuelve el siguiente requisito pendiente de la fase actual. */
export async function continuar(id: string) {
  if (procesando.has(id)) return;
  procesando.add(id);
  try {
    for (;;) {
      const e = get(id);
      if (!e || e.estado === "finalizado") return;
      const pend = e.requisitos.find((r) => r.fase === e.fase && !r.cumplido);
      if (!pend) {
        if (e.fase === 5) {
          mutar(id, (x) => ({ ...x, estado: "finalizado", calificacion: "E", consumo: 182.6, emisiones: 36.1 }));
          await decir(id, `Expediente finalizado. El certificado está inscrito en el **${registroDe(e.comunidad)}** y se ha enviado al cliente con la etiqueta energética.`);
          return;
        }
        const ya = e.mensajes.some((m) => m.tipo === "fase" && m.fase === e.fase);
        if (!ya) push(id, { id: nid("f"), autor: "agente", hora: ahora(), tipo: "fase", fase: e.fase, completada: true, avanzada: false });
        return;
      }
      if (pend.tipo === "auto") { await ejecutarTarea(id, pend.id); continue; }
      if (pend.tipo === "pregunta") {
        const abierta = e.mensajes.some((m) => m.tipo === "pregunta" && m.requisitoId === pend.id && !m.respuesta);
        const p = plantillaDe(pend.id);
        if (!abierta && p?.pregunta) {
          escribiendo.add(id); emit(); await esperar(600); escribiendo.delete(id);
          push(id, { id: nid("q"), autor: "agente", hora: ahora(), tipo: "pregunta", requisitoId: pend.id, contenido: p.pregunta, opciones: p.opciones ?? [] });
        }
        return;
      }
      // documentos: esperar a que el técnico los suba
      const faltan = e.requisitos.filter((r) => r.fase === e.fase && r.tipo === "documento" && !r.cumplido);
      await decir(id, `Para continuar me falta: ${faltan.map((f) => `**${f.label.toLowerCase()}**`).join(", ")}. Puedes subirlos en cualquier formato.`);
      return;
    }
  } finally {
    procesando.delete(id);
  }
}

function clasificar(nombre: string, pendientes: Requisito[]): Requisito | undefined {
  const n = nombre.toLowerCase();
  const reglas: [RegExp, string][] = [
    [/plano|alzado|planta|\.dwg$|\.dxf$/, "planos"],
    [/nota|escritura|registro/, "escritura"],
    [/factura|consumo|luz|gas|\.xlsx?$|\.csv$/, "facturas"],
    [/foto|img|\.jpe?g$|\.png$|\.heic$/, "fotos"],
  ];
  const hit = reglas.find(([re]) => re.test(n));
  return pendientes.find((p) => p.id === hit?.[1]) ?? pendientes[0];
}

export async function subirArchivos(id: string, archivos: { nombre: string }[]) {
  const formato = (n: string) => (n.split(".").pop() ?? "").toUpperCase();
  push(id, { id: nid("a"), autor: "tecnico", hora: ahora(), tipo: "archivos", archivos: archivos.map((a) => ({ nombre: a.nombre, formato: formato(a.nombre) })) });
  const mid = nid("t");
  push(id, { id: mid, autor: "agente", hora: ahora(), tipo: "tareas", titulo: `Analizando ${archivos.length} documento${archivos.length > 1 ? "s" : ""}`, pasos: [
    { label: "Lectura y OCR", estado: "ejecutando" }, { label: "Clasificación documental", estado: "pendiente" }, { label: "Extracción de datos", estado: "pendiente" }, { label: "Validación normativa", estado: "pendiente" },
  ] });
  for (let i = 0; i < 4; i++) {
    await esperar(550);
    mutar(id, (e) => ({ ...e, mensajes: e.mensajes.map((m) => (m.id === mid && m.tipo === "tareas" ? { ...m, pasos: m.pasos.map((p, j) => ({ ...p, estado: j <= i ? "hecho" : j === i + 1 ? "ejecutando" : "pendiente" })) } : m)) }));
  }
  for (const a of archivos) {
    const e = get(id);
    if (!e) return;
    const pendientes = e.requisitos.filter((r) => r.tipo === "documento" && !r.cumplido);
    const req = clasificar(a.nombre, pendientes);
    const p = req ? plantillaDe(req.id) : undefined;
    mutar(id, (x) => ({ ...x, documentos: [...x.documentos, { id: nid("d"), nombre: a.nombre, formato: formato(a.nombre), ...(req ? { requisitoId: req.id } : {}), subido: "Hoy" }] }));
    push(id, { id: nid("doc"), autor: "agente", hora: ahora(), tipo: "documento", documento: a.nombre, clasificacion: req?.label ?? "Documentación complementaria",
      extraidos: (p?.campos ?? []).filter((c) => c.valor).map((c, k) => ({ label: c.label, valor: c.valor ?? "", confianza: 0.97 - k * 0.06 })) });
    if (req) cumplir(id, req.id);
  }
  await continuar(id);
}

export async function responder(id: string, mensajeId: string, respuesta: string) {
  const e = get(id);
  const m = e?.mensajes.find((x) => x.id === mensajeId);
  if (!e || !m || m.tipo !== "pregunta") return;
  mutar(id, (x) => ({ ...x, mensajes: x.mensajes.map((y) => (y.id === mensajeId && y.tipo === "pregunta" ? { ...y, respuesta } : y)) }));
  push(id, { id: nid("m"), autor: "tecnico", hora: ahora(), tipo: "texto", contenido: respuesta });
  cumplir(id, m.requisitoId, respuesta);
  await decir(id, "Anotado y validado. Actualizo la ficha del inmueble.");
  await continuar(id);
}

export async function enviarTexto(id: string, texto: string) {
  const e = get(id);
  if (!e) return;
  const abierta = [...e.mensajes].reverse().find((m) => m.tipo === "pregunta" && !m.respuesta);
  if (abierta) return responder(id, abierta.id, texto);
  push(id, { id: nid("m"), autor: "tecnico", hora: ahora(), tipo: "texto", contenido: texto });
  await decir(id, "Entendido, lo incorporo como observación del técnico al expediente.");
  await continuar(id);
}

export async function avanzarFase(id: string) {
  const e = get(id);
  if (!e || e.fase === 5) return;
  const sig = (e.fase + 1) as FaseId;
  mutar(id, (x) => ({ ...x, fase: sig, mensajes: x.mensajes.map((m) => (m.tipo === "fase" && m.fase === e.fase ? { ...m, avanzada: true } : m)) }));
  await decir(id, `Pasamos a la fase **${sig}**. Reviso qué exige la normativa de ${e.comunidad} para esta etapa.`);
  await continuar(id);
}

export function crearExpediente(d: { direccion: string; municipio: string; comunidad: string; tipo: Expediente["tipo"]; cliente: string; responsableId: string }) {
  const n = 143 + expedientes.filter((e) => e.creado === "Hoy").length;
  const id = `EX-2026-0${n}`;
  const exp = construir({ id, referencia: d.direccion, ...d, fase: 1, creado: "Hoy", actualizado: `Hoy, ${ahora()}` });
  exp.mensajes = [{ id: nid("m"), autor: "agente", hora: ahora(), tipo: "texto", contenido: `Expediente **${id}** creado. Empiezo identificando el inmueble en ${d.municipio}.` }];
  expedientes = [exp, ...expedientes];
  emit();
  return id;
}

export function progreso(e: Expediente) {
  const total = e.requisitos.length;
  return Math.round((e.requisitos.filter((r) => r.cumplido).length / total) * 100);
}
