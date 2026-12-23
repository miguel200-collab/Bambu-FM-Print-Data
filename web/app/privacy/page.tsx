import type { Metadata } from "next";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LegalPrivacyContent } from "@/components/LegalPrivacyContent";
import { SiteFooter } from "@/components/SiteFooter";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: `Privacy — ${c.labDisplayName}`,
    description: `How the ${c.labDisplayName} Bambu Farm site handles student print data.`,
  };
}

export default function PrivacyPage() {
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
        <LegalPrivacyContent config={config} />
        <SiteFooter config={config} />
      </main>
    </>
  );
}