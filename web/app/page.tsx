import { ThemeToggle } from "@/components/ThemeToggle";
import { HomePageContent } from "@/components/HomePageContent";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";

export const dynamic = "force-dynamic";
export const revalidate = 0;

export default function Page() {
  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark" />
            MAKERLAB <span className="brand-dim">{"// CORNELL TECH"}</span>
          </div>
          <nav className="nav">
            <a href="#printers" className="active">Printers</a>
            <a href="#submit">Submit</a>
            <a href="/label">Label</a>
            <a href="/my-prints/request">My prints</a>
            <a href="#about">About</a>
          </nav>
          <div className="topbar-right">
            <ThemeToggle />
          </div>
        </div>
      </header>

      <main className="page">
        <PrinterStatusProvider>
          <HomePageContent />
        </PrinterStatusProvider>
      </main>

      <a className="fab" href="#submit" aria-label="Submit a print" title="Submit a print">
        <span className="mono">&gt;_</span>
      </a>
    </>
  );
}