// Adaptador: convierte el modelo Expediente del backend FastAPI al tipo Expediente del frontend
import { apiGet } from "./http";
import { FASES, plantillaDe, registroDe } from "./catalogo";
import type { Expediente, FaseId } from "./types";

interface BackendExpediente {
  id: string;
  titulo: string;
  municipio: string;
  comunidad: string;
  familia_label: string;
  estado: { value: "en_curso" | "registrado" | "subsanacion" };
  hallazgos_criticos_abiertos?: unknown[];
  actualizado?: string;
  calificacion_edificio?: { calificacion: string };
  consumo_ep?: number;
  emisiones_co2?: number;
  responsable?: { display_name: string };
  cliente?: string;
  direccion?: string;
  familia?: string;
  creado?: string;
}

function mapBackendToFrontend(backend: BackendExpediente): Expediente {
  const estadoMap: Record<string, "en_curso" | "finalizado"> = {
    "en_curso": "en_curso",
    "registrado": "finalizado",
  };

  const faseMap: Record<string, FaseId> = {
    "fase1": 1,
    "fase2": 2,
    "fase3": 3,
    "fase4": 4,
    "fase5": 5,
  };

  const fase: FaseId = (backend.familia?.match(/\d/)?.[0] as FaseId) || 1;
  const calificacion = backend.calificacion_edificio?.calificacion as any;

  return {
    id: backend.id,
    referencia: backend.titulo,
    cliente: backend.cliente || "Cliente",
    direccion: backend.direccion || "",
    municipio: backend.municipio,
    comunidad: backend.comunidad,
    tipo: "Vivienda", // Ajustable según familia_label
    responsableId: "u1", // TODO: mapear usuario real
    fase,
    estado: estadoMap[backend.estado.value] || "en_curso",
    ...(calificacion && { calificacion, consumo: backend.consumo_ep, emisiones: backend.emisiones_co2 }),
    creado: backend.creado || new Date().toLocaleDateString("es-ES"),
    actualizado: backend.actualizado || "Hoy",
    campos: [],
    requisitos: FASES.flatMap((f) =>
      (plantillaDe(f.id.toString()) || []).map((p: any) => ({
        id: p.id,
        fase: p.fase,
        label: p.label,
        tipo: p.tipo,
        norma: typeof p.norma === "function" ? p.norma(backend.comunidad) : p.norma,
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

export async function fetchExpediente(id: string): Promise<Expediente | null> {
  try {
    const backend = await apiGet<BackendExpediente>(`/api/cases/${id}`);
    return mapBackendToFrontend(backend);
  } catch (error) {
    console.error(`Error fetching expediente ${id}:`, error);
    return null;
  }
}
