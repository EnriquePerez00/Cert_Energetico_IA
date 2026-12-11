// Contrato de datos del frontend. Sustituir la implementación simulada (mock-store.ts) por el backend real.
export type FaseId = 1 | 2 | 3 | 4 | 5;
export type Calificacion = "A" | "B" | "C" | "D" | "E" | "F" | "G";
export type OrigenDato = "documento" | "tecnico" | "catastro" | "calculo";
export type TipoRequisito = "auto" | "pregunta" | "documento";

export interface Fase {
  id: FaseId;
  nombre: string;
  descripcion: string;
}

export interface Campo {
  clave: string;
  label: string;
  valor?: string;
  origen?: OrigenDato;
  fase: FaseId;
}

export interface Requisito {
  id: string;
  fase: FaseId;
  label: string;
  norma: string;
  tipo: TipoRequisito;
  cumplido: boolean;
}

export interface Documento {
  id: string;
  nombre: string;
  formato: string;
  requisitoId?: string;
  subido: string;
}

export interface PasoTarea {
  label: string;
  estado: "pendiente" | "ejecutando" | "hecho";
  resultado?: string;
}

interface MensajeBase {
  id: string;
  autor: "agente" | "tecnico";
  hora: string;
}
export type Mensaje =
  | (MensajeBase & { tipo: "texto"; contenido: string })
  | (MensajeBase & { tipo: "archivos"; archivos: { nombre: string; formato: string }[] })
  | (MensajeBase & { tipo: "tareas"; titulo: string; pasos: PasoTarea[] })
  | (MensajeBase & {
      tipo: "documento";
      documento: string;
      clasificacion: string;
      extraidos: { label: string; valor: string; confianza: number }[];
    })
  | (MensajeBase & {
      tipo: "pregunta";
      requisitoId: string;
      contenido: string;
      opciones: string[];
      respuesta?: string;
    })
  | (MensajeBase & { tipo: "fase"; fase: FaseId; completada: boolean; avanzada: boolean });

export interface PerfilUsuario {
  nif: string;
  telefono: string;
  numeroColegiado: string;
  tituloHabilitante: string;
  emailFacturacion: string;
  facturaEmpresa: boolean;
  razonSocial?: string;
  cif?: string;
  domicilioSocial?: string;
  codigoPostal?: string;
  municipioFiscal?: string;
  provinciaFiscal?: string;
  iban?: string;
  dir3OrganoGestor?: string;
  dir3UnidadTramitadora?: string;
  dir3OficinaContable?: string;
}

export interface Usuario {
  id: string;
  nombre: string;
  email: string;
  rol: "Administrador" | "Técnico certificador" | "Colaborador";
  iniciales: string;
  activos: number;
  perfil?: PerfilUsuario;
}

export interface Expediente {
  id: string;
  referencia: string;
  cliente: string;
  direccion: string;
  municipio: string;
  comunidad: string;
  tipo: "Vivienda" | "Edificio residencial" | "Local terciario";
  responsableId: string;
  fase: FaseId;
  estado: "en_curso" | "finalizado";
  calificacion?: Calificacion;
  consumo?: number;
  emisiones?: number;
  creado: string;
  actualizado: string;
  campos: Campo[];
  requisitos: Requisito[];
  documentos: Documento[];
  mensajes: Mensaje[];
}
