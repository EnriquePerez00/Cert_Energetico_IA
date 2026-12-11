import { Check } from "lucide-react";
import { FASES } from "@/lib/api/catalogo";
import type { Expediente } from "@/lib/api/types";
import { cn } from "@/lib/utils";

export function estadoFase(exp: Expediente, faseId: number) {
  const reqs = exp.requisitos.filter((r) => r.fase === faseId);
  const ok = reqs.filter((r) => r.cumplido).length;
  const hecha = exp.estado === "finalizado" || faseId < exp.fase;
  const actual = faseId === exp.fase && exp.estado !== "finalizado";
  return { reqs, ok, hecha, actual, pct: Math.round((ok / Math.max(reqs.length, 1)) * 100) };
}

export function PhaseBar({ exp, compacta }: { exp: Expediente; compacta?: boolean }) {
  return (
    <ol className="grid grid-cols-5 gap-1.5" aria-label="Fases del expediente">
      {FASES.map((f) => {
        const { reqs, ok, hecha, actual, pct } = estadoFase(exp, f.id);
        return (
          <li key={f.id} className="min-w-0" title={f.nombre}>
            <div className="h-1 overflow-hidden rounded-full bg-border">
              <div className={cn("h-full rounded-full transition-all duration-700", hecha ? "bg-primary" : "bg-warning")} style={{ width: `${hecha ? 100 : actual ? Math.max(pct, 6) : 0}%` }} />
            </div>
            {!compacta && (
              <div className="mt-2 flex items-start gap-2">
                <span className={cn("flex size-5 shrink-0 items-center justify-center rounded-full border text-[10px] font-semibold",
                  hecha ? "border-primary bg-primary text-primary-foreground" : actual ? "border-foreground text-foreground" : "border-border text-muted-foreground")}>
                  {hecha ? <Check className="size-3" /> : f.id}
                </span>
                <div className="min-w-0">
                  <p className={cn("truncate text-xs font-medium", !hecha && !actual && "text-muted-foreground")}>{f.nombre}</p>
                  <p className="text-[11px] tabular-nums text-muted-foreground">{ok}/{reqs.length} requisitos</p>
                </div>
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
