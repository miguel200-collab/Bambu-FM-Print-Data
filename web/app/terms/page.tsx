import type { Metadata } from "next";
import { TermsPageView } from "@/components/TermsPageView";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: `Terms — ${c.labDisplayName}`,
    description: `Terms for using the ${c.labDisplayName} Bambu Farm student upload site.`,
  };
}

export default function TermsPage() {
  return <TermsPageView config={getSiteLegalConfig()} />;
}