import { SiteTopbar } from "@/components/SiteTopbar";
import type { SiteLegalConfig } from "@/lib/siteLegal";

type Props = {
  config: SiteLegalConfig;
  problem?: string | null;
};

/** Static shell of /my-prints for config leak tests (no signed token or client fetches). */
export function MyPrintsPageView({ config, problem }: Props) {
  return (
    <>
      <SiteTopbar config={config} active="myprints" />
      <main className="page">
        <section className="hero">
          <h1 className="hero-title">
            <span className="plus">+</span>MY <span className="dim">{"// PRINTS"}</span>
          </h1>
          <p className="hero-sub">
            Your prints from the last 14 days.
          </p>
        </section>
        {problem ? <div className="form-msg err">{problem}</div> : null}
      </main>
    </>
  );
}