"use client";

import { useSuspenseQuery } from "@tanstack/react-query";
import { Link, createFileRoute } from "@tanstack/react-router";
import { LayoutGrid, List, Search } from "lucide-react";
import { ChipCalificacion } from "@/components/enomia/brand";
import { PhaseBar } from "@/components/enomia/phase-bar";
import { Input } from "@/components/ui/input";
import { FASES } from "@/lib/api/catalogo";
import { fetchExpedientes } from "@/lib/api/expedientes";
import { cn } from "@/lib/utils";

function progreso(exp: any): number {
  return Math.round((exp.fase / 5) * 100);
}

interface Busqueda {
  estado?: "en_curso" | "finalizado";
  vista?: "lista" | "tablero";
  q?: string;
}

export const Route = createFileRoute("/app/")({
  validateSearch: (s: Record<string, unknown>): Busqueda => {
    const out: Busqueda = {};
    if (s["estado"] === "finalizado" || s["estado"] === "en_curso") out.estado = s["estado"];
    if (s["vista"] === "tablero" || s["vista"] === "lista") out.vista = s["vista"];
    if (typeof s["q"] === "string" && s["q"]) out.q = s["q"];
    return out;
  },
  beforeLoad: async () => {
    // Validar que el usuario está autenticado
    // TEMP: disabled in dev para testing
    if (typeof window === "undefined") return; // Skip en SSR
    try {
      const res = await fetch("/auth/validate", { credentials: "include" });
      if (!res.ok) {
        // Error - redirigir a login
        window.location.href = "/login";
        throw new Error("Not authenticated");
      }
    } catch (err) {
      // Redirigir a login si hay error
      window.location.href = "/login";
      throw err;
    }
  },
  head: () => ({
    meta: [
      { title: "Expedientes · EnomIA" },
      { name: "description", content: "Expedientes de certificaci\u00f3n energ\u00e9tica en curso y finalizados." },
      { property: "og:title", content: "Expedientes · EnomIA" },
      { property: "og:description", content: "Control de expedientes de certificaci\u00f3n energ\u00e9tica." },
    ],
  }),
  component: Panel,
});

function Panel() {
  const { estado = "en_curso", vista = "lista", q = "" } = Route.useSearch();
  const navigate = Route.useNavigate();

  const { data: todos = [] } = useSuspenseQuery({
    queryKey: ["expedientes"],
    queryFn: () => fetchExpedientes(),
  });

  const lista = todos.filter(
    (e) =>
      e.estado === estado &&
      (!q || `${e.id} ${e.referencia} ${e.cliente} ${e.municipio}`.toLowerCase().includes(q.toLowerCase()))
  );

  const enCurso = todos.filter((e) => e.estado === "en_curso");
  const kpis = [
    { l: "En curso", v: enCurso.length },
    { l: "Pendientes de documentaci\u00f3n", v: enCurso.filter((e) => e.fase === 2).length },
    { l: "Listos para emitir", v: enCurso.filter((e) => e.fase === 5).length },
    { l: "Finalizados este mes", v: todos.filter((e) => e.estado === "finalizado").length },
  ];

  return (
    <div className="mx-auto max-w-7xl px-8 py-8">
      <h1 className="text-2xl font-semibold">Expedientes</h1>
      <p className="mt-1 text-sm text-muted-foreground">Seguimiento de certificados energ\u00e9ticos de toda la organizaci\u00f3n.</p>

      <div className="mt-6 grid grid-cols-4 divide-x rounded-lg border bg-card">
        {kpis.map((k) => (
          <div key={k.l} className="px-5 py-4">
            <p className="text-xs text-muted-foreground">{k.l}</p>
            <p className="mt-1 font-display text-2xl font-semibold tabular-nums">{k.v}</p>
          </div>
        ))}
      </div>

      <div className="mt-8 flex items-center gap-3">
        <div className="flex rounded-md border bg-card p-0.5 text-sm">
          {(["en_curso", "finalizado"] as const).map((e) => (
            <Link
              key={e}
              to="/app"
              search={(p) => ({ ...p, estado: e })}
              className={cn(
                "rounded px-3 py-1.5",
                estado === e ? "bg-ink text-ink-foreground" : "text-muted-foreground hover:text-foreground"
              )}
            >
              {e === "en_curso" ? "En curso" : "Finalizados"}
            </Link>
          ))}
        </div>
        <div className="relative ml-auto w-72">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) =>
              void navigate({
                to: ".",
                search: ({ q: _q, ...p }) => (e.target.value ? { ...p, q: e.target.value } : p),
                replace: true,
              })
            }
            placeholder="Buscar expediente, cliente, municipio"
            className="bg-card pl-8"
          />
        </div>
        <div className="flex rounded-md border bg-card p-0.5">
          {([["lista", List], ["tablero", LayoutGrid]] as const).map(([v, I]) => (
            <Link
              key={v}
              to="/app"
              search={(p) => ({ ...p, vista: v })}
              aria-label={`Vista ${v}`}
              className={cn("rounded p-1.5", vista === v ? "bg-muted text-foreground" : "text-muted-foreground")}
            >
              <I className="size-4" />
            </Link>
          ))}
        </div>
      </div>

      {vista === "lista" || estado === "finalizado" ? (
        <div className="mt-4 overflow-hidden rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2.5 font-medium">Expediente</th>
                <th className="px-4 py-2.5 font-medium">Inmueble</th>
                <th className="w-72 px-4 py-2.5 font-medium">Progreso por fases</th>
                <th className="px-4 py-2.5 font-medium">Responsable</th>
                <th className="px-4 py-2.5 font-medium">Calif.</th>
                <th className="px-4 py-2.5 font-medium">Actualizado</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {lista.map((e) => (
                <tr key={e.id} className="hover:bg-muted/40">
                  <td className="px-4 py-3">
                    <Link to="/app/expedientes/$id" params={{ id: e.id }} className="font-medium hover:text-primary">
                      {e.id}
                    </Link>
                    <p className="text-xs text-muted-foreground">{e.tipo}</p>
                  </td>
                  <td className="px-4 py-3">
                    <p>{e.referencia}</p>
                    <p className="text-xs text-muted-foreground">
                      {e.municipio} · {e.comunidad}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <PhaseBar exp={e} compacta />
                    <p className="mt-1.5 text-xs text-muted-foreground">
                      {e.estado === "finalizado" ? "Registrado" : `Fase ${e.fase} · ${FASES[e.fase - 1]?.nombre}`} ·{" "}
                      {progreso(e)}%
                    </p>
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">{e.cliente}</td>
                  <td className="px-4 py-3">
                    <ChipCalificacion valor={e.calificacion} />
                  </td>
                  <td className="px-4 py-3 text-xs text-muted-foreground">{e.actualizado}</td>
                </tr>
              ))}
              {lista.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-muted-foreground">
                    No hay expedientes que coincidan.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="mt-4 grid grid-cols-5 gap-3">
          {FASES.map((f) => (
            <div key={f.id} className="rounded-lg border bg-muted/40 p-2">
              <p className="px-1.5 py-1 text-xs font-semibold">
                {f.id}. {f.nombre} <span className="font-normal text-muted-foreground">({lista.filter((e) => e.fase === f.id).length})</span>
              </p>
              <div className="mt-1 space-y-2">
                {lista
                  .filter((e) => e.fase === f.id)
                  .map((e) => (
                    <Link
                      key={e.id}
                      to="/app/expedientes/$id"
                      params={{ id: e.id }}
                      className="block rounded-md border bg-card p-3 hover:border-primary"
                    >
                      <p className="text-xs font-medium">{e.id}</p>
                      <p className="mt-0.5 truncate text-sm">{e.referencia}</p>
                      <p className="text-xs text-muted-foreground">{e.municipio}</p>
                      <div className="mt-2 h-1 rounded-full bg-border">
                        <div className="h-full rounded-full bg-primary" style={{ width: `${progreso(e)}%` }} />
                      </div>
                    </Link>
                  ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
