import { createFileRoute } from "@tanstack/react-router";
import { UserPlus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { USUARIOS, useExpedientes } from "@/lib/api/mock-store";

export const Route = createFileRoute("/app/equipo")({
  head: () => ({ meta: [{ title: "Equipo · EnomIA" }, { name: "description", content: "Usuarios, roles y carga de expedientes." }, { property: "og:title", content: "Equipo · EnomIA" }, { property: "og:description", content: "Usuarios y roles." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Equipo,
});

function Equipo() {
  const exps = useExpedientes();
  return (
    <div className="mx-auto max-w-5xl px-8 py-8">
      <div className="flex items-end justify-between">
        <div><h1 className="text-2xl font-semibold">Equipo</h1><p className="mt-1 text-sm text-muted-foreground">Méndez &amp; Ruiz Arquitectos · {USUARIOS.length} usuarios</p></div>
        <Button variant="outline"><UserPlus className="size-4" /> Invitar usuario</Button>
      </div>
      <div className="mt-6 overflow-hidden rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/50 text-left text-xs text-muted-foreground"><tr><th className="px-4 py-2.5 font-medium">Usuario</th><th className="px-4 py-2.5 font-medium">Rol</th><th className="px-4 py-2.5 font-medium">En curso</th><th className="px-4 py-2.5 font-medium">Finalizados</th></tr></thead>
          <tbody className="divide-y">
            {USUARIOS.map((u) => (
              <tr key={u.id}>
                <td className="px-4 py-3"><div className="flex items-center gap-3"><span className="flex size-8 items-center justify-center rounded-full bg-muted text-xs font-semibold">{u.iniciales}</span><div><p className="font-medium">{u.nombre}</p><p className="text-xs text-muted-foreground">{u.email}</p></div></div></td>
                <td className="px-4 py-3">{u.rol}</td>
                <td className="px-4 py-3 tabular-nums">{exps.filter((e) => e.responsableId === u.id && e.estado === "en_curso").length}</td>
                <td className="px-4 py-3 tabular-nums">{exps.filter((e) => e.responsableId === u.id && e.estado === "finalizado").length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
