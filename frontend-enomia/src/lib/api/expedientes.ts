// Adaptador: convierte el modelo Expediente del backend FastAPI al tipo Expediente del frontend
import { apiGet } from "./http";
import { FASES, plantillaDe, registroDe } from "./catalogo";
import type { Expediente, FaseId } from "./types";

/** Mapeo de códigos CCAA (ISO 3166-2:ES) a nombres de comunidades para registroDe() */
const CCAA_A_COMUNIDAD: Record<string, string> = {
  "ES-CT": "Cataluña",
  "ES-MD": "Comunidad de Madrid",
  "ES-AN": "Andalucía",
  "ES-VC": "Comunitat Valenciana",
  "ES-PV": "País Vasco",
  "ES-AR": "Aragón",
  // Expandir según se necesite
};

interface BackendExpediente {
  id: string;
  titulo: string;
  familia?: string;
  tipologia_edificatoria?: string;
  estado: string; // ← string plano, no objeto: "Recopilación documental", "Registrado / Etiqueta emitida", etc.
  inmueble: {
    municipio?: string;
    ccaa?: string;
    direccion?: string;
    titular_nombre?: string;
  };
  fases?: Array<{ code: string; title: string; status: string }>;
  created_at?: string;
  updated_at?: string;
  calificacion_edificio?: { calificacion?: string };
  consumo_ep?: number;
  emisiones_co2?: number;
}

/** Determina si un estado es "finalizado" (registrado o exento) */
function esFinalizado(estado: string): boolean {
  return (
    estado.includes("Registrado") ||
    estado.includes("Exento") ||
    estado.includes("No sujeto")
  );
}

/** Calcula la FaseId (1-5) del expediente basada en el array de fases */
function calcularFase(
  fases?: Array<{ code: string; status: string }>,
  estadoFinal?: boolean
): FaseId {
  if (!fases || fases.length === 0) return 1;

  // Si está finalizado, es Fase 5
  if (estadoFinal) return 5;

  // Buscar la primera fase en_curso
  const indexEnCurso = fases.findIndex((f) => f.status === "en_curso");
  if (indexEnCurso >= 0) return Math.min(indexEnCurso + 1, 5) as FaseId;

  // Si todas están completadas, es Fase 5; si ninguna está en curso, contar completadas
  const completadas = fases.filter((f) => f.status === "completada").length;
  return Math.min(completadas + 1, 5) as FaseId;
}

/** Mapea tipología/familia a tipo de inmueble frontend */
function mapearTipo(
  tipologia?: string,
  familia?: string
): "Vivienda" | "Edificio residencial" | "Local terciario" {
  const lower = `${tipologia || ""} ${familia || ""}`.toLowerCase();
  if (lower.includes("residencial") || lower.includes("bloque"))
    return "Edificio residencial";
  if (lower.includes("terciario") || lower.includes("oficina"))
    return "Local terciario";
  return "Vivienda";
}

/** Formatea una fecha ISO a string legible (es-ES) */
function formatearFecha(isoString?: string): string {
  if (!isoString) return "Hoy";
  try {
    const date = new Date(isoString);
    // Devolver "Hoy", "Ayer", "hace 2 días", etc.
    const hoy = new Date();
    const diff = Math.floor(
      (hoy.getTime() - date.getTime()) / (1000 * 60 * 60 * 24)
    );
    if (diff === 0) return "Hoy";
    if (diff === 1) return "Ayer";
    if (diff < 7) return `hace ${diff} días`;
    // Si es más antiguo, mostrar fecha
    return date.toLocaleDateString("es-ES", {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  } catch {
    return "Desconocido";
  }
}

function mapBackendToFrontend(backend: BackendExpediente): Expediente {
  const estadoFinal = esFinalizado(backend.estado);
  const fase = calcularFase(backend.fases, estadoFinal);
  const comunidad =
    CCAA_A_COMUNIDAD[backend.inmueble.ccaa || ""] || backend.inmueble.ccaa || "";
  const calificacion = backend.calificacion_edificio?.calificacion as any;

  return {
    id: backend.id,
    referencia: backend.titulo,
    cliente: backend.inmueble.titular_nombre || "Cliente",
    direccion: backend.inmueble.direccion || "",
    municipio: backend.inmueble.municipio || "",
    comunidad,
    tipo: mapearTipo(backend.tipologia_edificatoria, backend.familia),
    responsableId: "u1", // TODO: mapear usuario real desde backend
    fase,
    estado: estadoFinal ? "finalizado" : "en_curso",
    ...(calificacion && {
      calificacion,
      consumo: backend.consumo_ep,
      emisiones: backend.emisiones_co2,
    }),
    creado: formatearFecha(backend.created_at),
    actualizado: formatearFecha(backend.updated_at),
    campos: [],
    requisitos: FASES.flatMap((f) =>
      (plantillaDe(f.id.toString()) || []).map((p: any) => ({
        id: p.id,
        fase: p.fase,
        label: p.label,
        tipo: p.tipo,
        norma:
          typeof p.norma === "function" ? p.norma(comunidad) : p.norma,
        cumplido: p.fase < fase,
      }))
    ),
    documentos: [],
    mensajes: [],
  };
}

export async function fetchExpedientes(): Promise<Expediente[]> {
  try {
    const list = await apiGet<BackendExpediente[]>("/api/cases");
    return list.map(mapBackendToFrontend);
  } catch (error) {
    console.error("Error fetching expedientes:", error);
    return [];
  }
}

export async function fetchExpediente(
  id: string
): Promise<Expediente | null> {
  try {
    const backend = await apiGet<BackendExpediente>(`/api/cases/${id}`);
    return mapBackendToFrontend(backend);
  } catch (error) {
    console.error(`Error fetching expediente ${id}:`, error);
    return null;
  }
}

/** Crea un nuevo expediente en el backend con valores por defecto y devuelve su ID */
export async function crearExpedienteBackend(): Promise<string> {
  const apiUrl = import.meta.env.VITE_API_URL || "";
  const url = apiUrl ? `${apiUrl}/cases` : "/cases";
  
  // Usar form-urlencoded como espera el backend (POST /cases usa Form(...))
  const formData = new URLSearchParams();
  formData.append("titulo", "Nuevo expediente CEE");
  formData.append("ccaa", "ES-CT");
  formData.append("municipio", "Barcelona");
  formData.append("persona_rol", "propietario");
  
  const response = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "Accept": "application/json",
    },
    credentials: "include",
    body: formData.toString(),
  });
  
  if (!response.ok) {
    const error = await response.text();
    throw new Error(`Error creating case: ${response.status} - ${error}`);
  }
  
  // El endpoint devuelve JSON con el ID del caso creado
  const data = await response.json() as { id: string };
  return data.id;
}
