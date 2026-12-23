import { RequestPersonalLink } from "@/components/RequestPersonalLink";
import { SiteTopbar } from "@/components/SiteTopbar";
import { buildRequestLinkNeutralMessage, type SiteLegalConfig } from "@/lib/siteLegal";

type Props = {
  config: SiteLegalConfig;
  enabled: boolean;
};

export function MyPrintsRequestPageView({ config, enabled }: Props) {
  return (
    <>
      <SiteTopbar config={config} active="myprints" />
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
          {!enabled ? (
            <div className="center-note">Personal print links are not enabled on this site yet.</div>
          ) : (
            <RequestPersonalLink
              studentIdLabel={config.studentIdLabel}
              emailDomain={config.printFinishedEmailDomain}
              neutralMessageFallback={buildRequestLinkNeutralMessage(config)}
            />
          )}
        </section>
      </main>
    </>
  );
}