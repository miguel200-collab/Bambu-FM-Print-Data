import type { Metadata } from "next";
import { PersonalPrints } from "@/components/PersonalPrints";
import { SiteTopbar } from "@/components/SiteTopbar";
import { FAILURE_DEFINITION } from "@/lib/labeling";
import { getSiteLegalConfig } from "@/lib/siteLegal";
import {
  personalPrintLinkSecret,
  personalPrintLinksEnabled,
  verifyPersonalPrintToken,
} from "@/lib/personalPrintLinks";

export const dynamic = "force-dynamic";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return {
    title: c.myPrintsPageTitle,
    description: c.myPrintsPageDescription,
  };
}

export default function MyPrintsPage({
  searchParams,
}: {
  searchParams: { t?: string | string[] };
}) {
  const t = typeof searchParams.t === "string" ? searchParams.t : undefined;
  const legal = getSiteLegalConfig();
  const enabled = personalPrintLinksEnabled();
  const secret = personalPrintLinkSecret();
  const verified =
    enabled && secret && t ? verifyPersonalPrintToken(t, secret) : { ok: false as const, reason: "malformed" as const };

  let problem: string | null = null;
  if (!enabled) {
    problem = "Personal print links are not enabled on this site yet.";
  } else if (!t) {
    problem = "Open the link from your email, or request a new one.";
  } else if (!verified.ok) {
    problem =
      verified.reason === "expired"
        ? "This link has expired."
        : "This link is not valid.";
  }

  return (
    <>
      <SiteTopbar config={legal} active="myprints" />

      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>MY <span className="dim">{"// PRINTS"}</span>
          </h1>
          <p className="hero-sub">
            Your prints from the last 14 days.
          </p>
        </section>

        <section className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 01 ]</span>
              <span className="section-title">Your prints</span>
            </div>
            <span className="section-meta">signed link only</span>
          </div>
          <p>{FAILURE_DEFINITION}</p>
          {problem && (
            <div className="form-msg err" style={{ marginBottom: "1rem" }}>
              {problem}{" "}
              <a href="/my-prints/request" style={{ textDecoration: "underline" }}>
                Request a new link
              </a>
            </div>
          )}
          {verified.ok && t ? <PersonalPrints token={t} /> : null}
        </section>
      </main>
    </>
  );
}