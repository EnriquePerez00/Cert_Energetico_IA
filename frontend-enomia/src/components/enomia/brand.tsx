import { cn } from "@/lib/utils";
import type { Calificacion } from "@/lib/api/types";

export function Logo({ className, inverse }: { className?: string; inverse?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-2 font-display text-[17px] font-semibold tracking-tight", className)}>
      <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="7" className={inverse ? "fill-ink-foreground" : "fill-ink"} />
        <rect x="8" y="9" width="16" height="3" rx="1.5" className="fill-energy-a" />
        <rect x="8" y="14.5" width="12" height="3" rx="1.5" className="fill-energy-d" />
        <rect x="8" y="20" width="8" height="3" rx="1.5" className="fill-energy-g" />
      </svg>
      <span>Enom<span className="text-primary">IA</span></span>
    </span>
  );
}

const ESCALA: { l: Calificacion; c: string; w: string }[] = [
  { l: "A", c: "bg-energy-a", w: "w-[40%]" },
  { l: "B", c: "bg-energy-b", w: "w-[50%]" },
  { l: "C", c: "bg-energy-c", w: "w-[60%]" },
  { l: "D", c: "bg-energy-d", w: "w-[70%]" },
  { l: "E", c: "bg-energy-e", w: "w-[80%]" },
  { l: "F", c: "bg-energy-f", w: "w-[90%]" },
  { l: "G", c: "bg-energy-g", w: "w-full" },
];

export function EtiquetaEnergetica({ valor, compacta }: { valor?: Calificacion | undefined; compacta?: boolean }) {
  return (
    <div className="space-y-1">
      {ESCALA.map((e) => (
        <div key={e.l} className="flex items-center gap-2">
          <div className={cn("flex items-center rounded-r-sm px-2 font-display font-semibold text-ink", e.c, e.w, compacta ? "h-4 text-[10px]" : "h-6 text-xs", valor && valor !== e.l && "opacity-30")}>
            {e.l}
          </div>
          {valor === e.l && <span className="shrink-0 rounded-sm bg-ink px-1.5 py-0.5 text-[10px] font-semibold text-ink-foreground">◀ {e.l}</span>}
        </div>
      ))}
    </div>
  );
}

export function ChipCalificacion({ valor }: { valor?: Calificacion | undefined }) {
  if (!valor) return <span className="text-xs text-muted-foreground">—</span>;
  const c = ESCALA.find((e) => e.l === valor)?.c ?? "bg-muted";
  return <span className={cn("inline-flex size-6 items-center justify-center rounded-sm font-display text-xs font-bold text-ink", c)}>{valor}</span>;
}
