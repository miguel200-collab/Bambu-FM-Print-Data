import { LegalPrivacyContent } from "@/components/LegalPrivacyContent";
import { SiteTopbar } from "@/components/SiteTopbar";
import type { SiteLegalConfig } from "@/lib/siteLegal";

export function PrivacyPageView({ config }: { config: SiteLegalConfig }) {
  return (
    <>
      <SiteTopbar config={config} />
      <main className="page legal-page">
        <LegalPrivacyContent config={config} />
      </main>
    </>
  );
}