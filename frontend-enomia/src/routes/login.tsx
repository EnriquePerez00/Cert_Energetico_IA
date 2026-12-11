import { Link, createFileRoute, useNavigate } from "@tanstack/react-router";
import { Logo } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export const Route = createFileRoute("/login")({
  head: () => ({ meta: [{ title: "Acceder · EnomIA" }, { name: "description", content: "Acceso a la plataforma EnomIA." }, { property: "og:title", content: "Acceder · EnomIA" }, { property: "og:description", content: "Acceso a la plataforma EnomIA." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary" }] }),
  component: Login,
});

function Login() {
  const navigate = useNavigate();
  return (
    <div className="grid min-h-screen grid-cols-2">
      <div className="flex flex-col justify-between bg-ink p-10 text-ink-foreground">
        <Link to="/"><Logo inverse /></Link>
        <div>
          <p className="max-w-md font-display text-3xl font-semibold leading-tight">Del alta al registro, guiado por IA y conforme a la normativa vigente.</p>
          <p className="mt-4 text-sm opacity-70">RD 390/2021 · CTE DB-HE · registros autonómicos</p>
        </div>
        <p className="text-xs opacity-50">© 2026 EnomIA</p>
      </div>
      <div className="flex items-center justify-center p-10">
        <form className="w-full max-w-sm space-y-4" onSubmit={(e) => { e.preventDefault(); void navigate({ to: "/app" }); }}>
          <h1 className="text-2xl font-semibold">Acceder</h1>
          <div className="space-y-1.5"><Label htmlFor="email">Email profesional</Label><Input id="email" type="email" defaultValue="laura@arquitectura-mr.es" /></div>
          <div className="space-y-1.5"><Label htmlFor="pw">Contraseña</Label><Input id="pw" type="password" defaultValue="demo1234" /></div>
          <Button type="submit" className="w-full">Entrar</Button>
          <p className="text-center text-xs text-muted-foreground">Acceso de demostración: los datos de ejemplo ya están cargados.</p>
        </form>
      </div>
    </div>
  );
}
