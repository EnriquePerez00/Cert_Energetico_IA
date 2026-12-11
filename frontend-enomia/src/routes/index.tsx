import { Link, createFileRoute } from "@tanstack/react-router";
import { ArrowRight, Building2, Check, FileStack, Scale, Sparkles, Users } from "lucide-react";
import { EtiquetaEnergetica, Logo } from "@/components/enomia/brand";
import { Button } from "@/components/ui/button";
import { FASES } from "@/lib/api/catalogo";

export const Route = createFileRoute("/")({
  head: () => ({ meta: [{ title: "EnomIA · Certificados de eficiencia energética con IA" }, { name: "description", content: "Gestiona certificados energéticos de viviendas y edificios de principio a fin con un agente IA que recoge, valida y registra." }, { property: "og:title", content: "EnomIA · Certificados energéticos con IA" }, { property: "og:description", content: "Del alta al registro autonómico, guiado por un agente IA." }, { property: "og:type", content: "website" }, { name: "twitter:card", content: "summary_large_image" }] }),
  component: Index,
});

const DETALLE = [
  "Dirección o referencia catastral; el agente consulta el Catastro",
  "Sube planos, escrituras, facturas y fotos en cualquier formato",
  "EnomIA pregunta solo lo que falta tras la visita",
  "Cálculo con procedimiento reconocido y mejoras propuestas",
  "Firma, XML oficial y presentación en el registro autonómico",
];

function Index() {
  return (
    <div className="min-h-screen bg-background">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-8 py-5">
        <Logo />
        <nav className="flex items-center gap-6 text-sm text-muted-foreground">
          <a href="#proceso" className="hover:text-foreground">Proceso</a>
          <a href="#plataforma" className="hover:text-foreground">Plataforma</a>
          <Link to="/login" className="hover:text-foreground">Acceder</Link>
          <Button asChild size="sm"><Link to="/app">Ver demo</Link></Button>
        </nav>
      </header>

      <section className="mx-auto grid max-w-6xl grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] items-center gap-14 px-8 pt-16 pb-20">
        <div>
          <p className="inline-flex items-center gap-1.5 rounded-full border bg-card px-3 py-1 text-xs text-muted-foreground"><Sparkles className="size-3.5 text-primary" /> Para ingenierías y despachos de arquitectura</p>
          <h1 className="mt-6 text-5xl font-semibold leading-[1.05]">Certificados de eficiencia energética, del alta al registro.</h1>
          <p className="mt-5 max-w-lg text-lg text-muted-foreground">EnomIA es un agente que incorpora la documentación, valida cada dato contra la normativa nacional y autonómica vigente y te guía en lo que falta.</p>
          <div className="mt-8 flex gap-3">
            <Button asChild size="lg"><Link to="/app/expedientes/$id" params={{ id: "EX-2026-0142" }}>Probar un expediente <ArrowRight className="size-4" /></Link></Button>
            <Button asChild size="lg" variant="outline"><Link to="/app">Ver panel</Link></Button>
          </div>
        </div>
        <div className="rounded-xl border bg-card p-6 shadow-sm">
          <div className="flex items-center justify-between"><p className="text-sm font-semibold">EX-2026-0142 · C/ Ibiza 34</p><span className="rounded-sm bg-accent px-2 py-0.5 text-[11px] font-medium text-accent-foreground">Fase 4 de 5</span></div>
          <div className="mt-4 grid grid-cols-5 gap-1.5">{FASES.map((f) => <div key={f.id} className={f.id < 4 ? "h-1 rounded-full bg-primary" : f.id === 4 ? "h-1 rounded-full bg-warning" : "h-1 rounded-full bg-border"} />)}</div>
          <div className="mt-5 grid grid-cols-[minmax(0,1fr)_150px] gap-5">
            <div className="space-y-2 text-xs">
              <div className="rounded-md border bg-background p-2.5"><span className="font-semibold">EnomIA:</span> He clasificado 6 documentos y extraído 14 datos. Falta confirmar el aislamiento de fachada.</div>
              <div className="ml-auto w-fit rounded-md bg-ink px-2.5 py-1.5 text-ink-foreground">Sin aislamiento</div>
              <div className="rounded-md border border-dashed bg-background p-2.5"><Check className="mr-1 inline size-3 text-primary" />Cálculo energético ejecutado · 4/4</div>
            </div>
            <EtiquetaEnergetica valor="E" compacta />
          </div>
        </div>
      </section>

      <section id="proceso" className="border-y bg-card">
        <div className="mx-auto max-w-6xl px-8 py-20">
          <h2 className="text-3xl font-semibold">Un proceso, cinco fases, un único diálogo</h2>
          <p className="mt-2 max-w-2xl text-muted-foreground">El técnico conversa con EnomIA. El agente pregunta, valida y ejecuta las tareas en segundo plano, mostrando siempre qué está haciendo.</p>
          <ol className="mt-12 grid grid-cols-5 gap-4">
            {FASES.map((f, i) => (
              <li key={f.id} className="relative">
                <div className="flex items-center gap-2"><span className="flex size-8 items-center justify-center rounded-full bg-ink font-display text-sm font-semibold text-ink-foreground">{f.id}</span>{i < 4 && <span className="h-px flex-1 bg-border" />}</div>
                <p className="mt-4 font-display font-semibold">{f.nombre}</p>
                <p className="mt-1 text-sm text-muted-foreground">{DETALLE[i]}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="plataforma" className="mx-auto grid max-w-6xl grid-cols-4 gap-6 px-8 py-20">
        {[
          { i: Sparkles, t: "Agente que trabaja por ti", d: "Lee documentos, consulta fuentes oficiales y rellena la ficha con el origen de cada dato." },
          { i: Scale, t: "Normativa al día", d: "Requisitos del RD 390/2021, CTE y de cada registro autonómico, por fase." },
          { i: FileStack, t: "Cualquier formato", d: "PDF, DWG, DXF, fotografías, Excel, Word o XML, todo en el mismo chat." },
          { i: Users, t: "Multiusuario", d: "Expedientes en curso y finalizados de todo el equipo, con roles y responsables." },
        ].map((b) => (
          <div key={b.t}><b.i className="size-5 text-primary" /><p className="mt-3 font-display font-semibold">{b.t}</p><p className="mt-1 text-sm text-muted-foreground">{b.d}</p></div>
        ))}
      </section>

      <section className="bg-ink text-ink-foreground">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-8 py-14">
          <div className="flex items-center gap-4"><Building2 className="size-8 opacity-70" /><p className="font-display text-2xl font-semibold">Menos tiempo por certificado, cero requisitos olvidados.</p></div>
          <Button asChild size="lg" variant="secondary"><Link to="/app">Entrar en la demo</Link></Button>
        </div>
      </section>
      <footer className="mx-auto max-w-6xl px-8 py-8 text-xs text-muted-foreground">© 2026 EnomIA</footer>
    </div>
  );
}
