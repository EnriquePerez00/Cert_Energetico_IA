import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { ArrowUp, Check, ChevronDown, FileText, Loader2, Paperclip, Sparkles, UploadCloud } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FASES } from "@/lib/api/catalogo";
import { avanzarFase, continuar, enviarTexto, responder, subirArchivos, useEscribiendo } from "@/lib/api/mock-store";
import type { Expediente, Mensaje } from "@/lib/api/types";
import { cn } from "@/lib/utils";

const ACEPTA = ".pdf,.dwg,.dxf,.jpg,.jpeg,.png,.heic,.xml,.xls,.xlsx,.csv,.doc,.docx";

export function ChatAgente({ exp }: { exp: Expediente }) {
  const escribiendo = useEscribiendo(exp.id);
  const [texto, setTexto] = useState("");
  const [arrastrando, setArrastrando] = useState(false);
  const fin = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    fin.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [exp.mensajes.length, escribiendo]);

  useEffect(() => {
    if (exp.mensajes.length <= 1) void continuar(exp.id);
    // solo al abrir un expediente nuevo
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exp.id]);

  const subir = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    void subirArchivos(exp.id, Array.from(files).map((f) => ({ nombre: f.name })));
  };
  const enviar = () => {
    const t = texto.trim();
    if (!t) return;
    setTexto("");
    void enviarTexto(exp.id, t);
  };

  return (
    <section
      className={cn("relative flex min-h-0 flex-col bg-card", arrastrando && "ring-2 ring-primary ring-inset")}
      onDragOver={(e) => { e.preventDefault(); setArrastrando(true); }}
      onDragLeave={() => setArrastrando(false)}
      onDrop={(e) => { e.preventDefault(); setArrastrando(false); subir(e.dataTransfer.files); }}
    >
      <header className="flex items-center gap-3 border-b px-5 py-3">
        <span className="flex size-8 items-center justify-center rounded-md bg-ink text-ink-foreground"><Sparkles className="size-4" /></span>
        <div className="min-w-0">
          <p className="text-sm font-semibold">Agente EnomIA</p>
          <p className="truncate text-xs text-muted-foreground">Fase {exp.fase} · {FASES[exp.fase - 1]?.nombre} · normativa {exp.comunidad}</p>
        </div>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-5" data-testid="chat-mensajes">
        {exp.mensajes.map((m) => <Burbuja key={m.id} m={m} exp={exp} />)}
        {escribiendo && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="size-3.5 animate-spin" /> EnomIA está escribiendo…</div>
        )}
        <div ref={fin} />
      </div>

      {arrastrando && (
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 bg-background/90 text-sm font-medium">
          <UploadCloud className="size-8 text-primary" /> Suelta los documentos para que EnomIA los analice
        </div>
      )}

      <div className="border-t p-3">
        <div className="flex items-end gap-2 rounded-lg border bg-background p-2 focus-within:border-primary">
          <input ref={input} type="file" multiple accept={ACEPTA} className="hidden" aria-label="Subir documentos" onChange={(e) => { subir(e.target.files); e.target.value = ""; }} />
          <Button variant="ghost" size="icon" className="shrink-0" onClick={() => input.current?.click()} aria-label="Adjuntar documentos">
            <Paperclip className="size-4" />
          </Button>
          <textarea
            value={texto}
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); enviar(); } }}
            rows={1}
            placeholder={exp.estado === "finalizado" ? "Expediente finalizado" : "Escribe a EnomIA o arrastra documentos (PDF, DWG, fotos, Excel…)"}
            className="max-h-32 min-h-9 flex-1 resize-none bg-transparent py-2 text-sm outline-hidden placeholder:text-muted-foreground"
            aria-label="Mensaje para EnomIA"
          />
          <Button size="icon" className="shrink-0" onClick={enviar} disabled={!texto.trim()} aria-label="Enviar">
            <ArrowUp className="size-4" />
          </Button>
        </div>
        <p className="mt-1.5 px-1 text-[11px] text-muted-foreground">EnomIA valida cada dato contra el RD 390/2021, el CTE y los requisitos del registro de {exp.comunidad}.</p>
      </div>
    </section>
  );
}

function Burbuja({ m, exp }: { m: Mensaje; exp: Expediente }) {
  const tecnico = m.autor === "tecnico";
  return (
    <div className={cn("flex", tecnico ? "justify-end" : "justify-start")}>
      <div className={cn("max-w-[88%] min-w-0", tecnico && "text-right")}>
        <Contenido m={m} exp={exp} />
        <p className="mt-1 px-1 text-[10px] text-muted-foreground">{tecnico ? "Tú" : "EnomIA"} · {m.hora}</p>
      </div>
    </div>
  );
}

function Contenido({ m, exp }: { m: Mensaje; exp: Expediente }) {
  switch (m.tipo) {
    case "texto":
      return (
        <div className={cn("rounded-lg px-3.5 py-2.5 text-left text-sm leading-relaxed", m.autor === "tecnico" ? "bg-ink text-ink-foreground" : "border bg-background")}>
          <div className="space-y-2 [&_li]:ml-4 [&_li]:list-disc [&_strong]:font-semibold">
            <ReactMarkdown>{m.contenido}</ReactMarkdown>
          </div>
        </div>
      );
    case "archivos":
      return (
        <div className="flex flex-wrap justify-end gap-1.5">
          {m.archivos.map((a) => (
            <span key={a.nombre} className="inline-flex items-center gap-1.5 rounded-md border bg-background px-2.5 py-1.5 text-xs">
              <FileText className="size-3.5 text-muted-foreground" />
              <span className="max-w-48 truncate">{a.nombre}</span>
              <span className="rounded-sm bg-muted px-1 text-[10px] font-semibold text-muted-foreground">{a.formato}</span>
            </span>
          ))}
        </div>
      );
    case "tareas":
      return <Tareas m={m} />;
    case "documento":
      return (
        <div className="w-96 max-w-full overflow-hidden rounded-lg border bg-background text-left">
          <div className="flex items-center gap-2 border-b bg-muted/60 px-3 py-2">
            <FileText className="size-4 shrink-0 text-primary" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-semibold">{m.documento}</p>
              <p className="text-[11px] text-muted-foreground">Clasificado como: {m.clasificacion}</p>
            </div>
            <span className="shrink-0 rounded-sm bg-accent px-1.5 py-0.5 text-[10px] font-semibold text-accent-foreground">Validado</span>
          </div>
          {m.extraidos.length > 0 ? (
            <dl className="divide-y text-xs">
              {m.extraidos.map((x) => (
                <div key={x.label} className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 px-3 py-2">
                  <div className="min-w-0">
                    <dt className="text-muted-foreground">{x.label}</dt>
                    <dd className="font-medium">{x.valor}</dd>
                  </div>
                  <span className="self-center text-[11px] tabular-nums text-muted-foreground">{Math.round(x.confianza * 100)}%</span>
                </div>
              ))}
            </dl>
          ) : <p className="px-3 py-2 text-xs text-muted-foreground">Archivado en el expediente.</p>}
        </div>
      );
    case "pregunta":
      return (
        <div className="w-96 max-w-full rounded-lg border border-warning bg-warning-soft p-3 text-left">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Pregunta de validación</p>
          <div className="mt-1 text-sm [&_strong]:font-semibold"><ReactMarkdown>{m.contenido}</ReactMarkdown></div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {m.opciones.map((o) => (
              <Button key={o} size="sm" variant={m.respuesta === o ? "default" : "outline"} disabled={m.respuesta !== undefined} onClick={() => void responder(exp.id, m.id, o)} className={cn("h-7 text-xs", m.respuesta !== o && "bg-background")}>
                {m.respuesta === o && <Check className="size-3" />} {o}
              </Button>
            ))}
          </div>
        </div>
      );
    case "fase": {
      const f = FASES[m.fase - 1];
      const sig = FASES[m.fase];
      return (
        <div className="w-96 max-w-full rounded-lg border border-primary/40 bg-accent p-3 text-left">
          <p className="flex items-center gap-1.5 text-sm font-semibold text-accent-foreground"><Check className="size-4" /> Fase {m.fase} · {f?.nombre} completada</p>
          <p className="mt-1 text-xs text-accent-foreground/80">Todos los requisitos normativos de esta fase están validados.</p>
          {sig && !m.avanzada && (
            <Button size="sm" className="mt-3 h-8" onClick={() => void avanzarFase(exp.id)}>Avanzar a {sig.nombre}</Button>
          )}
        </div>
      );
    }
  }
}

function Tareas({ m }: { m: Extract<Mensaje, { tipo: "tareas" }> }) {
  const hechas = m.pasos.filter((p) => p.estado === "hecho").length;
  const enCurso = hechas < m.pasos.length;
  const [abierto, setAbierto] = useState(true);
  return (
    <div className="w-96 max-w-full rounded-lg border border-dashed bg-background text-left">
      <button className="flex w-full items-center gap-2 px-3 py-2 text-xs" onClick={() => setAbierto(!abierto)}>
        {enCurso ? <Loader2 className="size-3.5 animate-spin text-primary" /> : <Check className="size-3.5 text-primary" />}
        <span className="flex-1 truncate font-medium">{m.titulo}</span>
        <span className="tabular-nums text-muted-foreground">{hechas}/{m.pasos.length}</span>
        <ChevronDown className={cn("size-3.5 text-muted-foreground transition-transform", abierto && "rotate-180")} />
      </button>
      {abierto && (
        <ul className="space-y-1 border-t px-3 py-2">
          {m.pasos.map((p) => (
            <li key={p.label} className={cn("flex items-center gap-2 text-xs", p.estado === "pendiente" && "text-muted-foreground")}>
              {p.estado === "hecho" ? <Check className="size-3 text-primary" /> : p.estado === "ejecutando" ? <Loader2 className="size-3 animate-spin" /> : <span className="size-3 rounded-full border" />}
              {p.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
