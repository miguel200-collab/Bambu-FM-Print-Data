import { LegalTermsContent } from "@/components/LegalTermsContent";
import { SiteTopbar } from "@/components/SiteTopbar";
import type { SiteLegalConfig } from "@/lib/siteLegal";

export function TermsPageView({ config }: { config: SiteLegalConfig }) {
  return (
    <>
      <SiteTopbar config={config} />
      <main className="page legal-page">
        <LegalTermsContent config={config} />
      </main>
    </>
  );
}