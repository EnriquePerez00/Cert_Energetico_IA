import { Link, Outlet, createFileRoute } from "@tanstack/react-router";
import { FolderKanban, Plus, Users } from "lucide-react";
import { Logo } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";

export const Route = createFileRoute("/app")({
  component: AppLayout,
});

const NAV = [
  { to: "/app", label: "Expedientes", icon: FolderKanban },
  { to: "/app/equipo", label: "Equipo", icon: Users },
] as const;

function AppLayout() {
  return (
    <div className="flex h-screen min-h-0 bg-background">
      <aside className="flex w-60 shrink-0 flex-col border-r bg-sidebar">
        <div className="px-5 py-4"><Link to="/"><Logo /></Link></div>
        <div className="px-3">
          <Button asChild className="w-full justify-start"><Link to="/app/expedientes/nuevo"><Plus className="size-4" /> Nuevo expediente</Link></Button>
        </div>
        <nav className="mt-4 space-y-0.5 px-3">
          {NAV.map((n) => (
            <Link key={n.to} to={n.to} activeOptions={{ exact: n.to === "/app" }}
              className="flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:bg-sidebar-accent hover:text-foreground data-[status=active]:bg-sidebar-accent data-[status=active]:font-medium data-[status=active]:text-foreground">
              <n.icon className="size-4" /> {n.label}
            </Link>
          ))}
        </nav>
        <div className="mt-auto border-t p-4">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Organización</p>
          <p className="mt-1 text-sm font-medium">Méndez &amp; Ruiz Arquitectos</p>
          <div className="mt-3 flex items-center gap-2.5">
            <span className="flex size-8 items-center justify-center rounded-full bg-ink text-xs font-semibold text-ink-foreground">LM</span>
            <div className="min-w-0"><p className="truncate text-sm">Laura Méndez</p><p className="text-xs text-muted-foreground">Administrador</p></div>
          </div>
        </div>
      </aside>
      <main className="min-h-0 min-w-0 flex-1 overflow-y-auto"><Outlet /></main>
    </div>
  );
}
