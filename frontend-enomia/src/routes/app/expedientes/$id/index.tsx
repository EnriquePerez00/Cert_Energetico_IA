import { useSuspenseQuery } from "@tanstack/react-query";
import { Link, createFileRoute } from "@tanstack/react-router";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";
import { fetchExpediente } from "@/lib/api/expedientes";

// Loader: pre-fetch expediente antes de renderizar (evita hydration mismatch)
async function expedienteLoader({ params }: { params: { id: string } }) {
  try {
    return await fetchExpediente(params.id);
  } catch (error) {
    return null;
  }
}

export const Route = createFileRoute("/app/expedientes/$id/")({
  head: ({ params }) => ({
    meta: [{ title: `${params.id} · EnomIA` }, { name: "description", content: "Espacio de trabajo del expediente." }, { property: "og:title", content: `${params.id} · EnomIA` }],
  }),
  loader: expedienteLoader,
  component: Workspace,
});

function Workspace() {
  const { id } = Route.useParams();
  
  // Cargar expediente en cliente (evita SSR fetch relativo que causa TypeError)
  const { data: expediente } = useSuspenseQuery({
    queryKey: ["expediente", id],
    queryFn: () => fetchExpediente(id),
  });

  if (!expediente) {
    return (
      <div className="flex h-full min-h-0 flex-col">
        <header className="border-b bg-card px-6 pt-4 pb-4">
          <div className="flex items-center gap-4">
            <Button asChild variant="ghost" size="sm" className="-ml-2">
              <Link to="/app">
                <ArrowLeft className="size-4" /> Volver
              </Link>
            </Button>
            <div className="min-w-0 flex-1">
              <p className="text-xs text-muted-foreground">
                <Link to="/app" className="hover:text-foreground">Expedientes</Link> / {id}
              </p>
              <h1 className="mt-0.5 truncate text-lg font-semibold">{id}</h1>
            </div>
          </div>
        </header>
        <main className="flex flex-1 items-center justify-center">
          <div className="text-center">
            <p className="text-muted-foreground">Expediente no encontrado</p>
          </div>
        </main>
      </div>
    );
  }

  const apiUrl = import.meta.env.VITE_API_URL || "";
  const embedUrl = `${apiUrl}/embed/cases/${id}`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="border-b bg-card px-6 pt-4 pb-4">
        <div className="flex items-center gap-4">
          <Button asChild variant="ghost" size="sm" className="-ml-2">
            <Link to="/app">
              <ArrowLeft className="size-4" /> Volver
            </Link>
          </Button>
          <div className="min-w-0 flex-1">
            <p className="text-xs text-muted-foreground">
              <Link to="/app" className="hover:text-foreground">Expedientes</Link> / {id}
            </p>
            <h1 className="mt-0.5 truncate text-lg font-semibold">{id}</h1>
          </div>
        </div>
      </header>

      {/* Incrustar el workspace antiguo (FastAPI) en un iframe same-origin */}
      <div className="min-h-0 flex-1 overflow-hidden">
        <iframe
          src={embedUrl}
          title={`Workspace del expediente ${id}`}
          className="h-full w-full border-none"
          style={{ display: "block" }}
        />
      </div>
    </div>
  );
}
