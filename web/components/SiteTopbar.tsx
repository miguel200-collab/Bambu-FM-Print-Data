import { ThemeToggle } from "@/components/ThemeToggle";
import type { SiteLegalConfig } from "@/lib/siteLegal";

type NavActive = "printers" | "submit" | "label" | null;

type Props = {
  config: SiteLegalConfig;
  active?: NavActive;
  printersHref?: string;
  submitHref?: string;
  showAbout?: boolean;
};

export function SiteTopbar({
  config,
  active = null,
  printersHref = "/",
  submitHref = "/#submit",
  showAbout = false,
}: Props) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="brand">
          <span className="brand-mark" />
          {config.topbarBrandPrimary}
          {config.topbarBrandSuffix ? (
            <span className="brand-dim">{" // "}{config.topbarBrandSuffix}</span>
          ) : null}
        </div>
        <nav className="nav">
          <a href={printersHref} className={active === "printers" ? "active" : undefined}>
            Printers
          </a>
          <a href={submitHref} className={active === "submit" ? "active" : undefined}>
            Submit
          </a>
          <a href="/label" className={active === "label" ? "active" : undefined}>
            Label
          </a>
          {showAbout ? <a href="#about">About</a> : null}
        </nav>
        <div className="topbar-right">
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}