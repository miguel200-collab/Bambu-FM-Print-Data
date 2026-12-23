import type { Metadata } from "next";
import { RequestPersonalLink } from "@/components/RequestPersonalLink";
import { SiteTopbar } from "@/components/SiteTopbar";
import { buildRequestLinkNeutralMessage, getSiteLegalConfig } from "@/lib/siteLegal";
import { personalPrintLinksEnabled } from "@/lib/personalPrintLinks";

export const dynamic = "force-dynamic";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: c.myPrintsPageTitle,
    description: c.myPrintsRequestDescription,
  };
}

export default function RequestPersonalLinkPage() {
  const enabled = personalPrintLinksEnabled();
  const legal = getSiteLegalConfig();

  return (
    <>
      <SiteTopbar config={legal} active="myprints" />

      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>MY <span className="dim">{"// PRINTS"}</span>
          </h1>
          <p className="hero-sub">
            Get a private link to see your recent prints, label how they turned out, and download
            your own files from the lab station.
          </p>
        </section>

        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">Request your link</span>
            </div>
          </div>
          {!enabled ? (
            <div className="center-note">Personal print links are not enabled on this site yet.</div>
          ) : (
            <RequestPersonalLink
              studentIdLabel={legal.studentIdLabel}
              emailDomain={legal.printFinishedEmailDomain}
              neutralMessageFallback={buildRequestLinkNeutralMessage(legal)}
            />
          )}
        </section>
      </main>
    </>
  );
}