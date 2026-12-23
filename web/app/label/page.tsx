import type { Metadata } from "next";
import { LabelByLink } from "@/components/LabelByLink";
import { LabelPrints } from "@/components/LabelPrints";
import { SiteTopbar } from "@/components/SiteTopbar";
import { getSiteLegalConfig } from "@/lib/siteLegal";
import { FAILURE_DEFINITION } from "@/lib/labeling";
import { resolveLabelLink } from "@/lib/labelLinks";
import { personalPrintLinksEnabled } from "@/lib/personalPrintLinks";

// Depends on the ?t= query string (future email links).
export const dynamic = "force-dynamic";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: c.labelPageTitle,
    description: c.labelPageDescription,
  };
}

export default function LabelPage({
  searchParams,
}: {
  searchParams: { t?: string | string[] };
}) {
  const t = typeof searchParams.t === "string" ? searchParams.t : undefined;
  const { linked, problem } = resolveLabelLink(t);
  const legal = getSiteLegalConfig();
  const personalOn = personalPrintLinksEnabled();

  return (
    <>
      <SiteTopbar config={legal} active="label" />

      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>LABEL <span className="dim">{"// MY PRINT"}</span>
          </h1>
          <p className="hero-sub">
            Once your print is done, tell us how it turned out. Your answer is
            the ground truth for the lab&apos;s print-failure study — it takes
            ten seconds.
          </p>
        </section>

        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">How did it turn out?</span>
            </div>
            <span className="section-meta">last 14 days</span>
          </div>
          <p>{FAILURE_DEFINITION}</p>
          {problem && <div className="form-msg err" style={{ marginBottom: "1rem" }}>{problem}</div>}
          {linked ? (
            <LabelByLink token={linked.token} filename={linked.filename} printer={linked.printer} />
          ) : (
            <LabelPrints personalLinksEnabled={personalOn} />
          )}
        </section>
      </main>
    </>
  );
}