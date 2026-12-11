import { createFileRoute } from "@tanstack/react-router";
import { UserPlus, Edit2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { USUARIOS, useExpedientes } from "@/lib/api/mock-store";
import { useState } from "react";

export const Route = createFileRoute("/app/equipo")({
  head: () => ({ meta: [{ title: "Equipo · EnomIA" }, { name: "description", content: "Usuarios, roles y carga de expedientes." }, { property: "og:title", content: "Equipo · EnomIA" }, { property: "og:description", content: "Usuarios y roles." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Equipo,
});

function Equipo() {
  const exps = useExpedientes();
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);

  const handleEditClick = (userId: string) => {
    setSelectedUserId(userId);
  };

  const handleCloseModal = () => {
    setSelectedUserId(null);
  };

  return (
    <div className="mx-auto max-w-5xl px-8 py-8">
      <div className="flex items-end justify-between">
        <div><h1 className="text-2xl font-semibold">Equipo</h1><p className="mt-1 text-sm text-muted-foreground">Méndez &amp; Ruiz Arquitectos · {USUARIOS.length} usuarios</p></div>
        <Button variant="outline"><UserPlus className="size-4" /> Invitar usuario</Button>
      </div>
      <div className="mt-6 overflow-hidden rounded-lg border bg-card">
        <table className="w-full text-sm">
          <thead className="border-b bg-muted/50 text-left text-xs text-muted-foreground"><tr><th className="px-4 py-2.5 font-medium">Usuario</th><th className="px-4 py-2.5 font-medium">Rol</th><th className="px-4 py-2.5 font-medium">En curso</th><th className="px-4 py-2.5 font-medium">Finalizados</th><th className="px-4 py-2.5 font-medium">Acciones</th></tr></thead>
          <tbody className="divide-y">
            {USUARIOS.map((u) => (
              <tr key={u.id}>
                <td className="px-4 py-3"><div className="flex items-center gap-3"><span className="flex size-8 items-center justify-center rounded-full bg-muted text-xs font-semibold">{u.iniciales}</span><div><p className="font-medium">{u.nombre}</p><p className="text-xs text-muted-foreground">{u.email}</p></div></div></td>
                <td className="px-4 py-3">{u.rol}</td>
                <td className="px-4 py-3 tabular-nums">{exps.filter((e) => e.responsableId === u.id && e.estado === "en_curso").length}</td>
                <td className="px-4 py-3 tabular-nums">{exps.filter((e) => e.responsableId === u.id && e.estado === "finalizado").length}</td>
                <td className="px-4 py-3">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => handleEditClick(u.id)}
                    className="gap-2"
                  >
                    <Edit2 className="size-3.5" />
                    Editar
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Modal de edición de ficha */}
      {selectedUserId && (
        <UserProfileModal
          userId={selectedUserId}
          userName={USUARIOS.find((u) => u.id === selectedUserId)?.nombre || ""}
          onClose={handleCloseModal}
        />
      )}
    </div>
  );
}

function UserProfileModal({ userId, userName, onClose }: { userId: string; userName: string; onClose: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="relative w-full max-w-2xl rounded-lg bg-white shadow-lg">
        {/* Header */}
        <div className="flex items-center justify-between border-b bg-slate-50 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold">Ficha de usuario</h2>
            <p className="mt-0.5 text-sm text-slate-600">{userName}</p>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1 hover:bg-slate-200 transition"
            aria-label="Cerrar"
          >
            <X className="size-5" />
          </button>
        </div>

        {/* Iframe con el formulario */}
        <iframe
          src={`http://127.0.0.1:8081/user-profile?user_id=${userId}`}
          className="h-96 w-full border-0"
          title={`Ficha de ${userName}`}
        />

        {/* Footer */}
        <div className="border-t bg-slate-50 px-6 py-3 flex justify-end">
          <Button variant="outline" onClick={onClose}>
            Cerrar
          </Button>
        </div>
      </div>
    </div>
  );
}
