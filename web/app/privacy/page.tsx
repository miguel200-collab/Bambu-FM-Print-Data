import type { Metadata } from "next";
import { PrivacyPageView } from "@/components/PrivacyPageView";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: `Privacy — ${c.labDisplayName}`,
    description: `How the ${c.labDisplayName} Bambu Farm site handles student print data.`,
  };
}

export default function PrivacyPage() {
  return <PrivacyPageView config={getSiteLegalConfig()} />;
}