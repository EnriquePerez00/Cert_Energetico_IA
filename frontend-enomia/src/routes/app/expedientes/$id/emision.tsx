import { Link, createFileRoute } from "@tanstack/react-router";
import { Check, Download, Loader2 } from "lucide-react";
import { EtiquetaEnergetica } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";
import { registroDe } from "@/lib/api/catalogo";
import { useExpediente, usuario } from "@/lib/api/mock-store";
import type { Calificacion } from "@/lib/api/types";

export const Route = createFileRoute("/app/expedientes/$id/emision")({
  head: ({ params }) => ({ meta: [{ title: `Emisión ${params.id} · EnomIA` }, { name: "description", content: "Emisión y registro del certificado energético." }, { property: "og:title", content: "Emisión · EnomIA" }, { property: "og:description", content: "Emisión y registro del certificado." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Emision,
});

function Emision() {
  const { id } = Route.useParams();
  const exp = useExpediente(id);
  if (!exp) return <div className="p-10 text-sm">Expediente no encontrado.</div>;
  const calif = (exp.calificacion ?? exp.campos.find((c) => c.clave === "calificacion")?.valor) as Calificacion | undefined;
  const reqs = exp.requisitos.filter((r) => r.fase === 5);
  const campo = (k: string) => exp.campos.find((c) => c.clave === k)?.valor ?? "—";

  return (
    <div className="mx-auto max-w-6xl px-8 py-8">
      <p className="text-xs text-muted-foreground"><Link to="/app" className="hover:text-foreground">Expedientes</Link> / <Link to="/app/expedientes/$id" params={{ id }} className="hover:text-foreground">{id}</Link> / Emisión</p>
      <h1 className="mt-1 text-2xl font-semibold">Emisión y registro</h1>
      <div className="mt-6 grid grid-cols-[minmax(0,1fr)_340px] gap-6">
        <div className="rounded-lg border bg-card p-8">
          <div className="flex items-start justify-between border-b pb-4">
            <div><p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Certificado de eficiencia energética</p><p className="mt-1 font-display text-lg font-semibold">{exp.direccion}, {exp.municipio}</p></div>
            <p className="text-right text-xs text-muted-foreground">Nº registro<br /><span className="font-medium text-foreground">{campo("nregistro")}</span></p>
          </div>
          <div className="mt-6 grid grid-cols-2 gap-8">
            <EtiquetaEnergetica valor={calif} />
            <dl className="space-y-3 text-sm">
              {[["Referencia catastral", campo("refcat")], ["Superficie útil", campo("superficie")], ["Energía primaria no renovable", campo("consumoEP")], ["Técnico", campo("colegiado")], ["Procedimiento", "CE3X v2.3 · documento reconocido"], ["Mejoras", campo("mejoras")]].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd className="font-medium">{v}</dd></div>
              ))}
            </dl>
          </div>
        </div>
        <div className="space-y-4">
          <div className="rounded-lg border bg-card p-4">
            <p className="text-sm font-semibold">Estado del registro</p>
            <p className="mt-0.5 text-xs text-muted-foreground">{registroDe(exp.comunidad)}</p>
            <ul className="mt-3 space-y-2">
              {reqs.map((r) => (
                <li key={r.id} className="flex items-center gap-2 text-sm">{r.cumplido ? <Check className="size-4 text-primary" /> : <Loader2 className="size-4 text-warning" />}{r.label}</li>
              ))}
            </ul>
            {exp.estado !== "finalizado" && <Button asChild size="sm" className="mt-4 w-full"><Link to="/app/expedientes/$id" params={{ id }}>Continuar con EnomIA</Link></Button>}
          </div>
          <div className="rounded-lg border bg-card p-4">
            <p className="text-sm font-semibold">Descargas</p>
            {["Certificado firmado (PDF)", "Etiqueta energética (PDF)", "Archivo oficial (XML)", "Justificante de registro"].map((d) => (
              <Button key={d} variant="ghost" size="sm" className="mt-1 w-full justify-start" disabled={exp.estado !== "finalizado"}><Download className="size-4" /> {d}</Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">Responsable: {usuario(exp.responsableId)?.nombre} · Cliente: {exp.cliente}</p>
        </div>
      </div>
    </div>
  );
}
