import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LegalTermsContent } from "@/components/LegalTermsContent";
import { SiteFooter } from "@/components/SiteFooter";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: `Terms — ${c.labDisplayName}`,
    description: `Terms for using the ${c.labDisplayName} Bambu Farm student upload site.`,
  };
}

export default function TermsPage() {
  const config = getSiteLegalConfig();
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" />
            MAKERLAB <span className="brand-dim">{"// CORNELL TECH"}</span>
          </div>
          <nav className="nav">
            <a href="/">Printers</a>
            <a href="/#submit">Submit</a>
            <a href="/label">Label</a>
          </nav>
          <div className="topbar-right">
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="page legal-page">
        <LegalTermsContent config={config} />
        <SiteFooter config={config} />
      </main>
    </>
  );
}