import { createFileRoute } from "@tanstack/react-router";
import { UserPlus, Edit2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { USUARIOS, useExpedientes } from "@/lib/api/mock-store";
import { useState } from "react";
import type { Usuario, PerfilUsuario } from "@/lib/api/types";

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

      {selectedUserId && (
        <UserProfileModal
          user={USUARIOS.find((u) => u.id === selectedUserId)!}
          onClose={handleCloseModal}
        />
      )}
    </div>
  );
}

interface UserProfileModalProps {
  user: Usuario;
  onClose: () => void;
}

function UserProfileModal({ user, onClose }: UserProfileModalProps) {
  const [formData, setFormData] = useState<PerfilUsuario | undefined>(
    user.perfil || {
      nif: "",
      telefono: "",
      numeroColegiado: "",
      tituloHabilitante: "",
      emailFacturacion: "",
      facturaEmpresa: false,
      razonSocial: "",
      cif: "",
      domicilioSocial: "",
      codigoPostal: "",
      municipioFiscal: "",
      provinciaFiscal: "",
      iban: "",
      dir3OrganoGestor: "",
      dir3UnidadTramitadora: "",
      dir3OficinaContable: "",
    }
  );

  const handleInputChange = (field: keyof PerfilUsuario, value: string | boolean) => {
    setFormData((prev) => ({
      ...prev!,
      [field]: value,
    }));
  };

  const handleSave = () => {
    console.log("Datos guardados:", formData);
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
      <div className="relative w-full max-w-2xl rounded-lg bg-background shadow-lg border border-border max-h-[90vh] flex flex-col">
        {/* Header compacto */}
        <div className="flex items-center justify-between border-b border-border px-6 py-4 shrink-0">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-full bg-muted text-sm font-semibold">
              {user.iniciales}
            </span>
            <div>
              <h2 className="text-base font-semibold">{user.nombre}</h2>
              <p className="text-xs text-muted-foreground">{user.email}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-md p-1.5 hover:bg-muted transition"
            aria-label="Cerrar"
          >
            <X className="size-5" />
          </button>
        </div>

        {/* Contenido con scroll */}
        <div className="overflow-y-auto flex-1 px-6 py-4 space-y-4">
          {/* Datos del Profesional */}
          <div className="space-y-3">
            <h3 className="text-sm font-semibold text-foreground">Datos del Profesional</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label className="text-xs">NIF / NIE</Label>
                <Input
                  type="text"
                  value={formData?.nif || ""}
                  onChange={(e) => handleInputChange("nif", e.target.value)}
                  placeholder="Ej. 39713652W"
                  className="text-xs h-8 mt-1"
                />
              </div>
              <div>
                <Label className="text-xs">Teléfono</Label>
                <Input
                  type="tel"
                  value={formData?.telefono || ""}
                  onChange={(e) => handleInputChange("telefono", e.target.value)}
                  placeholder="Ej. 677147932"
                  className="text-xs h-8 mt-1"
                />
              </div>
              <div>
                <Label className="text-xs">Número Colegiado</Label>
                <Input
                  type="text"
                  value={formData?.numeroColegiado || ""}
                  onChange={(e) => handleInputChange("numeroColegiado", e.target.value)}
                  placeholder="Ej. COAC-45821"
                  className="text-xs h-8 mt-1"
                />
              </div>
              <div>
                <Label className="text-xs">Título Habilitante</Label>
                <Input
                  type="text"
                  value={formData?.tituloHabilitante || ""}
                  onChange={(e) => handleInputChange("tituloHabilitante", e.target.value)}
                  placeholder="Ej. Arquitecto"
                  className="text-xs h-8 mt-1"
                />
              </div>
            </div>
          </div>

          {/* Facturación */}
          <div className="space-y-3 pt-2 border-t border-border">
            <h3 className="text-sm font-semibold text-foreground">Facturación</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label className="text-xs">Email de Facturación</Label>
                <Input
                  type="email"
                  value={formData?.emailFacturacion || ""}
                  onChange={(e) => handleInputChange("emailFacturacion", e.target.value)}
                  placeholder="facturas@email.es"
                  className="text-xs h-8 mt-1"
                />
              </div>
              <div>
                <Label className="text-xs">IBAN</Label>
                <Input
                  type="text"
                  value={formData?.iban || ""}
                  onChange={(e) => handleInputChange("iban", e.target.value)}
                  placeholder="ES00 0000 0000 0000 0000 0000"
                  className="text-xs h-8 mt-1 font-mono"
                />
              </div>
            </div>

            {/* Checkbox Factura como Empresa */}
            <div className="flex items-start gap-2 pt-2">
              <input
                type="checkbox"
                id="factura_empresa"
                checked={formData?.facturaEmpresa || false}
                onChange={(e) => handleInputChange("facturaEmpresa", e.target.checked)}
                className="mt-1 rounded"
              />
              <label htmlFor="factura_empresa" className="text-xs cursor-pointer">
                <span className="font-medium text-foreground">Facturar como empresa</span>
                <p className="text-muted-foreground">Si las facturas se emiten como sociedad/empresa</p>
              </label>
            </div>

            {/* Campos de Empresa */}
            {formData?.facturaEmpresa && (
              <EmpresaFields formData={formData} handleInputChange={handleInputChange} />
            )}

            {/* DIR3 */}
            {formData?.facturaEmpresa && (
              <Dir3Fields formData={formData} handleInputChange={handleInputChange} />
            )}
          </div>
        </div>

        {/* Footer con botones */}
        <div className="border-t border-border px-6 py-3 flex justify-end gap-2 shrink-0 bg-muted/30">
          <Button variant="outline" size="sm" onClick={onClose}>
            Cancelar
          </Button>
          <Button size="sm" onClick={handleSave}>
            Guardar cambios
          </Button>
        </div>
      </div>
    </div>
  );
}

function EmpresaFields({ formData, handleInputChange }: { formData: PerfilUsuario | undefined; handleInputChange: (field: keyof PerfilUsuario, value: string | boolean) => void }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2 pl-6 border-l-2 border-muted">
      <div>
        <Label className="text-xs">Razón Social</Label>
        <Input
          type="text"
          value={formData?.razonSocial || ""}
          onChange={(e) => handleInputChange("razonSocial", e.target.value)}
          placeholder="Empresa S.L."
          className="text-xs h-8 mt-1"
        />
      </div>
      <div>
        <Label className="text-xs">CIF</Label>
        <Input
          type="text"
          value={formData?.cif || ""}
          onChange={(e) => handleInputChange("cif", e.target.value)}
          placeholder="B-12345678"
          className="text-xs h-8 mt-1 uppercase"
        />
      </div>
      <div className="sm:col-span-2">
        <Label className="text-xs">Domicilio Social</Label>
        <Input
          type="text"
          value={formData?.domicilioSocial || ""}
          onChange={(e) => handleInputChange("domicilioSocial", e.target.value)}
          placeholder="Carrer d'Aragó 250, Planta 4ª"
          className="text-xs h-8 mt-1"
        />
      </div>
      <div>
        <Label className="text-xs">C.P.</Label>
        <Input
          type="text"
          value={formData?.codigoPostal || ""}
          onChange={(e) => handleInputChange("codigoPostal", e.target.value)}
          placeholder="08007"
          className="text-xs h-8 mt-1"
        />
      </div>
      <div>
        <Label className="text-xs">Municipio</Label>
        <Input
          type="text"
          value={formData?.municipioFiscal || ""}
          onChange={(e) => handleInputChange("municipioFiscal", e.target.value)}
          placeholder="Barcelona"
          className="text-xs h-8 mt-1"
        />
      </div>
      <div>
        <Label className="text-xs">Provincia</Label>
        <Input
          type="text"
          value={formData?.provinciaFiscal || ""}
          onChange={(e) => handleInputChange("provinciaFiscal", e.target.value)}
          placeholder="Barcelona"
          className="text-xs h-8 mt-1"
        />
      </div>
    </div>
  );
}

function Dir3Fields({ formData, handleInputChange }: { formData: PerfilUsuario | undefined; handleInputChange: (field: keyof PerfilUsuario, value: string | boolean) => void }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 pl-6 border-l-2 border-muted">
      <div>
        <Label className="text-xs">Órgano Gestor (DIR3)</Label>
        <Input
          type="text"
          value={formData?.dir3OrganoGestor || ""}
          onChange={(e) => handleInputChange("dir3OrganoGestor", e.target.value)}
          placeholder="Ej. A09000001"
          className="text-xs h-8 mt-1 font-mono uppercase"
        />
      </div>
      <div>
        <Label className="text-xs">Unidad Tramitadora (DIR3)</Label>
        <Input
          type="text"
          value={formData?.dir3UnidadTramitadora || ""}
          onChange={(e) => handleInputChange("dir3UnidadTramitadora", e.target.value)}
          placeholder="Ej. GE0000001"
          className="text-xs h-8 mt-1 font-mono uppercase"
        />
      </div>
      <div>
        <Label className="text-xs">Oficina Contable (DIR3)</Label>
        <Input
          type="text"
          value={formData?.dir3OficinaContable || ""}
          onChange={(e) => handleInputChange("dir3OficinaContable", e.target.value)}
          placeholder="Ej. A09000002"
          className="text-xs h-8 mt-1 font-mono uppercase"
        />
      </div>
    </div>
  );
}
