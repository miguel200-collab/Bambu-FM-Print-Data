import { ThemeToggle } from "@/components/ThemeToggle";
import type { SiteLegalConfig } from "@/lib/siteLegal";

type NavActive = "printers" | "submit" | "label" | "myprints" | null;

type Props = {
  config: SiteLegalConfig;
  active?: NavActive;
  printersHref?: string;
  submitHref?: string;
  showAbout?: boolean;
  showMyPrints?: boolean;
};

export function SiteTopbar({
  config,
  active = null,
  printersHref = "/",
  submitHref = "/#submit",
  showAbout = false,
  showMyPrints = true,
}: Props) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <a className="brand" href="/">
          <span className="brand-mark" />
          {config.topbarBrandPrimary}
          {config.topbarBrandSuffix ? (
            <span className="brand-dim">{" // "}{config.topbarBrandSuffix}</span>
          ) : null}
        </a>
        <nav className="nav" aria-label="Primary">
          <a href={printersHref} className={active === "printers" ? "active" : undefined}>
            Printers
          </a>
          <a href={submitHref} className={active === "submit" ? "active" : undefined}>
            Submit
          </a>
          <a href="/label" className={active === "label" ? "active" : undefined}>
            Label a print
          </a>
          {showMyPrints ? (
            <a href="/my-prints/request" className={active === "myprints" ? "active" : undefined}>
              My prints
            </a>
          ) : null}
          {showAbout ? <a href="#about">About</a> : null}
        </nav>
        <div className="topbar-right">
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
