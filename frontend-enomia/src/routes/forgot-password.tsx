import { Link, createFileRoute } from "@tanstack/react-router";
import { Logo } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export const Route = createFileRoute("/forgot-password")({
  head: () => ({
    meta: [
      { title: "Recuperar Acceso · EnomIA" },
      { name: "description", content: "Recupera tu acceso a EnomIA." },
    ],
  }),
  component: ForgotPassword,
});

function ForgotPassword() {
  return (
    <div className="grid min-h-screen grid-cols-2">
      <div className="flex flex-col justify-between bg-ink p-10 text-ink-foreground">
        <Link to="/">
          <Logo inverse />
        </Link>
        <div>
          <p className="max-w-md font-display text-3xl font-semibold leading-tight">
            Recupera tu acceso a la plataforma.
          </p>
          <p className="mt-4 text-sm opacity-70">Te ayudaremos a reactivar tu cuenta en minutos.</p>
        </div>
        <p className="text-xs opacity-50">© 2026 EnomIA</p>
      </div>

      <div className="flex items-center justify-center p-10">
        <div className="w-full max-w-sm space-y-6">
          <h2 className="text-2xl font-semibold">Recuperar Contraseña</h2>
          <p className="text-sm text-muted-foreground">
            Ingresa tu email y recibirás instrucciones para recuperar tu acceso.
          </p>
          <form className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" placeholder="tu@email.com" />
            </div>
            <Button type="submit" className="w-full" disabled>
              Enviar Instrucciones (Próximamente)
            </Button>
          </form>
          <div className="text-center">
            <p className="text-sm text-muted-foreground">¿Recordaste tu contraseña?</p>
            <Link to="/login" className="text-sm font-medium text-primary hover:underline">
              Volver al login
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
