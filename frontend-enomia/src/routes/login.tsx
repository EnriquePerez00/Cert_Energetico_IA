import { Link, createFileRoute, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { Logo } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Mail, AlertCircle } from "lucide-react";

export const Route = createFileRoute("/login")({
  head: () => ({
    meta: [
      { title: "Acceder · EnomIA" },
      { name: "description", content: "Acceso a la plataforma EnomIA." },
      { property: "og:title", content: "Acceder · EnomIA" },
      { property: "og:description", content: "Acceso a la plataforma EnomIA." },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Login,
});

function Login() {
  const navigate = useNavigate();
  const [tab, setTab] = useState<"login" | "register" | "forgot">("login");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // === LOGIN ===
  const handleLogin = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    const formData = new FormData(e.currentTarget);
    const email = formData.get("email") as string;
    const password = formData.get("password") as string;

    try {
      const res = await fetch("/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ email, password }),
        credentials: "include",
      });

      if (res.ok) {
        // Redirect realizado por el servidor; navegar aquí también
        navigate({ to: "/app" });
      } else {
        setError("Email o contraseña inválidos");
      }
    } catch (err) {
      setError(`Error: ${err instanceof Error ? err.message : "Desconocido"}`);
    } finally {
      setLoading(false);
    }
  };

  // === REGISTER ===
  const handleRegister = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    const formData = new FormData(e.currentTarget);
    const email = formData.get("email") as string;
    const password = formData.get("password") as string;
    const confirmPassword = formData.get("confirmPassword") as string;
    const displayName = formData.get("displayName") as string;

    // Validaciones
    if (!displayName.trim()) {
      setError("Por favor ingresa tu nombre");
      setLoading(false);
      return;
    }
    if (password.length < 8) {
      setError("La contraseña debe tener al menos 8 caracteres");
      setLoading(false);
      return;
    }
    if (password !== confirmPassword) {
      setError("Las contraseñas no coinciden");
      setLoading(false);
      return;
    }

    try {
      const res = await fetch("/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({ email, password, display_name: displayName }),
        credentials: "include",
      });

      if (res.ok) {
        navigate({ to: "/app" });
      } else {
        setError("No se pudo crear la cuenta. Email ya registrado?");
      }
    } catch (err) {
      setError(`Error: ${err instanceof Error ? err.message : "Desconocido"}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="grid min-h-screen grid-cols-2">
      {/* Left Panel */}
      <div className="flex flex-col justify-between bg-ink p-10 text-ink-foreground">
        <Link to="/">
          <Logo inverse />
        </Link>
        <div>
          <p className="max-w-md font-display text-3xl font-semibold leading-tight">
            Del alta al registro, guiado por IA y conforme a la normativa vigente.
          </p>
          <p className="mt-4 text-sm opacity-70">RD 390/2021 · CTE DB-HE · registros autonómicos</p>
        </div>
        <p className="text-xs opacity-50">© 2026 EnomIA</p>
      </div>

      {/* Right Panel */}
      <div className="flex items-center justify-center p-10">
        <div className="w-full max-w-sm space-y-6">
          {/* Tabs */}
          <div className="flex border-b border-border">
            <button
              onClick={() => { setTab("login"); setError(""); }}
              className={`flex-1 pb-3 text-sm font-medium transition-colors ${
                tab === "login"
                  ? "border-b-2 border-primary text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Acceder
            </button>
            <button
              onClick={() => { setTab("register"); setError(""); }}
              className={`flex-1 pb-3 text-sm font-medium transition-colors ${
                tab === "register"
                  ? "border-b-2 border-primary text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Crear Cuenta
            </button>
            <button
              onClick={() => { setTab("forgot"); setError(""); }}
              className={`flex-1 pb-3 text-sm font-medium transition-colors ${
                tab === "forgot"
                  ? "border-b-2 border-primary text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              ¿Olvidé?
            </button>
          </div>

          {/* Error */}
          {error && (
            <div className="rounded-md bg-destructive/10 border border-destructive/30 p-3 flex gap-2 text-sm text-destructive">
              <AlertCircle className="size-4 mt-0.5 flex-shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* LOGIN TAB */}
          {tab === "login" && (
            <form onSubmit={handleLogin} className="space-y-4">
              <h2 className="text-2xl font-semibold">Acceder</h2>
              <div className="space-y-1.5">
                <Label htmlFor="login-email">Email</Label>
                <Input
                  id="login-email"
                  name="email"
                  type="email"
                  defaultValue="test@enomia.com"
                  placeholder="tu@email.com"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="login-password">Contraseña</Label>
                <Input
                  id="login-password"
                  name="password"
                  type="password"
                  defaultValue="demo1234"
                  placeholder="••••••••"
                  required
                />
              </div>
              <Button type="submit" className="w-full" disabled={loading}>
                {loading ? "Accediendo..." : "Entrar"}
              </Button>
              <p className="text-center text-xs text-muted-foreground">
                Demo: test@enomia.com / demo1234
              </p>
            </form>
          )}

          {/* REGISTER TAB */}
          {tab === "register" && (
            <form onSubmit={handleRegister} className="space-y-4">
              <h2 className="text-2xl font-semibold">Crear Cuenta</h2>
              <div className="space-y-1.5">
                <Label htmlFor="register-name">Nombre Completo</Label>
                <Input
                  id="register-name"
                  name="displayName"
                  type="text"
                  placeholder="Juan García López"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="register-email">Email Profesional</Label>
                <Input
                  id="register-email"
                  name="email"
                  type="email"
                  placeholder="tu@empresa.com"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="register-password">Contraseña</Label>
                <Input
                  id="register-password"
                  name="password"
                  type="password"
                  placeholder="Mínimo 8 caracteres"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="register-confirm">Confirmar Contraseña</Label>
                <Input
                  id="register-confirm"
                  name="confirmPassword"
                  type="password"
                  placeholder="••••••••"
                  required
                />
              </div>
              <Button type="submit" className="w-full" disabled={loading}>
                {loading ? "Creando..." : "Crear Cuenta"}
              </Button>
              <p className="text-center text-xs text-muted-foreground">
                Al crear una cuenta aceptas los términos de servicio.
              </p>
            </form>
          )}

          {/* FORGOT PASSWORD TAB */}
          {tab === "forgot" && (
            <div className="space-y-4">
              <h2 className="text-2xl font-semibold">Recuperar Acceso</h2>
              <p className="text-sm text-muted-foreground">
                Por favor, ponte en contacto con el administrador para recuperar tu acceso.
              </p>
              <div className="rounded-md bg-muted p-4 space-y-2">
                <div className="flex gap-2">
                  <Mail className="size-4 mt-0.5 flex-shrink-0 text-muted-foreground" />
                  <div className="text-sm">
                    <p className="font-medium">soporte@enomia.com</p>
                    <p className="text-xs text-muted-foreground">Responderemos en 24 horas</p>
                  </div>
                </div>
              </div>
              <Button
                onClick={() => setTab("login")}
                variant="outline"
                className="w-full"
              >
                Volver al login
              </Button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
