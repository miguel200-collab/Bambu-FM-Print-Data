import type { Metadata } from "next";
import { AuditLabelQueue } from "@/components/AuditLabelQueue";
import { SiteTopbar } from "@/components/SiteTopbar";
import { getSiteLegalConfig } from "@/lib/siteLegal";
import { FAILURE_DEFINITION } from "@/lib/labeling";

export const dynamic = "force-dynamic";

export function generateMetadata(): Metadata {
  return {
    title: "Second label — audit",
    description: "Independent second label for selected finished prints.",
  };
}

export default function AuditPage() {
  const legal = getSiteLegalConfig();
  return (
    <>
      <SiteTopbar config={legal} />
      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>AUDIT <span className="dim">{"// SECOND LABEL"}</span>
          </h1>
          <p className="hero-sub">
            Label selected finished prints without seeing the first label or the printer verdict.
          </p>
        </section>
        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">How did it turn out?</span>
            </div>
            <span className="section-meta">blind queue</span>
          </div>
          <p>{FAILURE_DEFINITION}</p>
          <AuditLabelQueue />
        </section>
      </main>
    </>
  );
}
