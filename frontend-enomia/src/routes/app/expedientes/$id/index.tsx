import { Link, createFileRoute } from "@tanstack/react-router";
import { ArrowRight, Check, Circle, FileText, Scale } from "lucide-react";
import { ChatAgente } from "@/components/enomia/chat";
import { EtiquetaEnergetica } from "@/components/enomia/brand";
import { PhaseBar, estadoFase } from "@/components/enomia/phase-bar";
import { Button } from "@/components/ui/button";
import { FASES, registroDe } from "@/lib/api/catalogo";
import { progreso, useExpediente, usuario } from "@/lib/api/mock-store";
import type { Calificacion, OrigenDato } from "@/lib/api/types";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/app/expedientes/$id/")({
  head: ({ params }) => ({ meta: [{ title: `${params.id} · EnomIA` }, { name: "description", content: "Espacio de trabajo del expediente con el agente EnomIA." }, { property: "og:title", content: `${params.id} · EnomIA` }, { property: "og:description", content: "Espacio de trabajo del expediente." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Workspace,
});

const ORIGEN: Record<OrigenDato, string> = { documento: "Documento", tecnico: "Técnico", catastro: "Catastro", calculo: "Cálculo" };

function Workspace() {
  const { id } = Route.useParams();
  const exp = useExpediente(id);
  if (!exp) return <div className="p-10 text-sm">Expediente no encontrado. <Link to="/app" className="text-primary">Volver</Link></div>;
  const calif = exp.campos.find((c) => c.clave === "calificacion")?.valor as Calificacion | undefined;
  const ficha: { label: string; valor?: string | undefined; origen?: OrigenDato | undefined }[] = [
    { label: "Dirección", valor: exp.direccion },
    { label: "Tipo", valor: exp.tipo },
    ...exp.campos.filter((c) => c.fase <= exp.fase || c.valor),
  ];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="border-b bg-card px-6 pt-4 pb-4">
        <div className="flex items-center gap-4">
          <div className="min-w-0 flex-1">
            <p className="text-xs text-muted-foreground"><Link to="/app" className="hover:text-foreground">Expedientes</Link> / {exp.id}</p>
            <h1 className="mt-0.5 truncate text-lg font-semibold">{exp.referencia} <span className="font-normal text-muted-foreground">· {exp.municipio}</span></h1>
          </div>
          <div className="text-right text-xs text-muted-foreground"><p>{exp.cliente}</p><p>Responsable: {usuario(exp.responsableId)?.nombre}</p></div>
          <span className="font-display text-2xl font-semibold tabular-nums">{progreso(exp)}%</span>
          {(exp.fase === 5 || exp.estado === "finalizado") && (
            <Button asChild variant="outline" size="sm"><Link to="/app/expedientes/$id/emision" params={{ id: exp.id }}>Emisión <ArrowRight className="size-4" /></Link></Button>
          )}
        </div>
        <div className="mt-4"><PhaseBar exp={exp} /></div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[280px_minmax(0,1fr)_320px]">
        <aside className="min-h-0 overflow-y-auto border-r p-4">
          <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground"><Scale className="size-3.5" /> Requisitos normativos</p>
          <p className="mt-1 text-[11px] text-muted-foreground">RD 390/2021 · CTE DB-HE · {exp.comunidad}</p>
          <div className="mt-4 space-y-5">
            {FASES.map((f) => {
              const st = estadoFase(exp, f.id);
              return (
                <div key={f.id} className={cn(!st.actual && !st.hecha && "opacity-60")}>
                  <p className={cn("text-xs font-semibold", st.actual && "text-primary")}>{f.id}. {f.nombre}</p>
                  <ul className="mt-1.5 space-y-1.5">
                    {st.reqs.map((r) => (
                      <li key={r.id} className="flex gap-2 text-xs">
                        {r.cumplido ? <Check className="mt-0.5 size-3.5 shrink-0 text-primary" /> : <Circle className={cn("mt-0.5 size-3.5 shrink-0", st.actual ? "text-warning" : "text-border")} />}
                        <span className="min-w-0"><span className={cn(r.cumplido && "text-muted-foreground")}>{r.label}</span><span className="block text-[10px] text-muted-foreground">{r.norma}</span></span>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </aside>

        <ChatAgente exp={exp} />

        <aside className="min-h-0 overflow-y-auto border-l p-4">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Ficha del inmueble</p>
          <dl className="mt-3 divide-y rounded-md border bg-card text-xs">
            {ficha.map((c) => (
              <div key={c.label} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 px-3 py-2">
                <div className="min-w-0"><dt className="text-muted-foreground">{c.label}</dt><dd className={cn("mt-0.5 font-medium", !c.valor && "font-normal text-muted-foreground italic")}>{c.valor ?? "Pendiente"}</dd></div>
                {c.origen && <span className="self-start rounded-sm bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">{ORIGEN[c.origen]}</span>}
              </div>
            ))}
          </dl>

          <p className="mt-6 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Documentos ({exp.documentos.length})</p>
          <ul className="mt-2 space-y-1.5">
            {exp.documentos.map((d) => (
              <li key={d.id} className="flex items-center gap-2 rounded-md border bg-card px-2.5 py-2 text-xs"><FileText className="size-3.5 shrink-0 text-muted-foreground" /><span className="min-w-0 flex-1 truncate">{d.nombre}</span><span className="text-[10px] text-muted-foreground">{d.formato}</span></li>
            ))}
            {exp.documentos.length === 0 && <li className="text-xs text-muted-foreground">Aún no hay documentos.</li>}
          </ul>

          <p className="mt-6 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Calificación energética</p>
          <div className="mt-2 rounded-md border bg-card p-3">
            <EtiquetaEnergetica valor={calif} compacta />
            <p className="mt-2 text-[11px] text-muted-foreground">{calif ? "Resultado del cálculo" : "Se obtiene en la fase 4"}</p>
          </div>
          <p className="mt-4 text-[11px] text-muted-foreground">Registro: {registroDe(exp.comunidad)}</p>
        </aside>
      </div>
    </div>
  );
}
