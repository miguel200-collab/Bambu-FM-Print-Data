import { getSiteLegalConfig, type SiteLegalConfig } from "@/lib/siteLegal";

type Props = { config?: SiteLegalConfig };

export function SiteFooter({ config = getSiteLegalConfig() }: Props) {
  return (
    <footer className="footer">
      <div className="footer-brand">
        <span>{config.footerPrimary}</span>
        <span>{config.footerSecondary}</span>
      </div>
      <nav className="footer-nav" aria-label="Site">
        <a href="/privacy">Privacy</a>
        <a href="/terms">Terms</a>
        {config.institutionPrivacyUrl ? (
          <a href={config.institutionPrivacyUrl} rel="noopener noreferrer">
            {config.organizationName} privacy
          </a>
        ) : null}
        {config.accessibilityUrl ? (
          <a href={config.accessibilityUrl} rel="noopener noreferrer">
            Accessibility
          </a>
        ) : null}
      </nav>
    </footer>
  );
}