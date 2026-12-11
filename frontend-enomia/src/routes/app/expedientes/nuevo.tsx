import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { COMUNIDADES } from "@/lib/api/catalogo";
import { USUARIOS, crearExpediente } from "@/lib/api/mock-store";
import type { Expediente } from "@/lib/api/types";

export const Route = createFileRoute("/app/expedientes/nuevo")({
  head: () => ({ meta: [{ title: "Nuevo expediente · EnomIA" }, { name: "description", content: "Alta rápida de un expediente de certificación energética." }, { property: "og:title", content: "Nuevo expediente · EnomIA" }, { property: "og:description", content: "Alta rápida de expediente." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Nuevo,
});

const sel = "h-9 w-full rounded-md border border-input bg-card px-3 text-sm";
const TIPOS: Expediente["tipo"][] = ["Vivienda", "Edificio residencial", "Local terciario"];

function Nuevo() {
  const navigate = useNavigate();
  const [f, setF] = useState({ direccion: "", municipio: "", comunidad: "Comunidad de Madrid", tipo: "Vivienda" as Expediente["tipo"], cliente: "", responsableId: "u1" });
  const ok = f.direccion.trim() && f.municipio.trim() && f.cliente.trim();
  return (
    <div className="mx-auto max-w-xl px-8 py-10">
      <h1 className="text-2xl font-semibold">Nuevo expediente</h1>
      <p className="mt-1 text-sm text-muted-foreground">Solo lo imprescindible. EnomIA completará el resto contigo en el chat.</p>
      <form className="mt-8 space-y-4 rounded-lg border bg-card p-6" onSubmit={(e) => { e.preventDefault(); if (!ok) return; const id = crearExpediente(f); void navigate({ to: "/app/expedientes/$id", params: { id } }); }}>
        <div className="space-y-1.5"><Label htmlFor="dir">Dirección o referencia catastral</Label><Input id="dir" value={f.direccion} onChange={(e) => setF({ ...f, direccion: e.target.value })} placeholder="Calle Alcalá 120, 4ºA" /></div>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-1.5"><Label htmlFor="mun">Municipio</Label><Input id="mun" value={f.municipio} onChange={(e) => setF({ ...f, municipio: e.target.value })} placeholder="Madrid" /></div>
          <div className="space-y-1.5"><Label htmlFor="ccaa">Comunidad autónoma</Label><select id="ccaa" className={sel} value={f.comunidad} onChange={(e) => setF({ ...f, comunidad: e.target.value })}>{Object.keys(COMUNIDADES).map((c) => <option key={c}>{c}</option>)}</select></div>
        </div>
        <div className="grid grid-cols-2 gap-4">
          <div className="space-y-1.5"><Label htmlFor="tipo">Tipo de inmueble</Label><select id="tipo" className={sel} value={f.tipo} onChange={(e) => setF({ ...f, tipo: TIPOS.find((t) => t === e.target.value) ?? "Vivienda" })}>{TIPOS.map((c) => <option key={c}>{c}</option>)}</select></div>
          <div className="space-y-1.5"><Label htmlFor="resp">Responsable</Label><select id="resp" className={sel} value={f.responsableId} onChange={(e) => setF({ ...f, responsableId: e.target.value })}>{USUARIOS.filter((u) => u.rol !== "Colaborador").map((u) => <option key={u.id} value={u.id}>{u.nombre}</option>)}</select></div>
        </div>
        <div className="space-y-1.5"><Label htmlFor="cli">Cliente</Label><Input id="cli" value={f.cliente} onChange={(e) => setF({ ...f, cliente: e.target.value })} placeholder="Nombre o razón social" /></div>
        <Button type="submit" className="w-full" disabled={!ok}><Sparkles className="size-4" /> Crear y abrir con EnomIA</Button>
      </form>
    </div>
  );
}
