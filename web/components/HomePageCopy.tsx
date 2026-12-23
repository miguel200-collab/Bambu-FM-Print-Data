import { SiteTopbar } from "@/components/SiteTopbar";
import type { SiteLegalConfig } from "@/lib/siteLegal";

/** Marketing copy blocks from the home page (for config leak tests). */
export function HomePageCopy({ config }: { config: SiteLegalConfig }) {
  return (
    <>
      <SiteTopbar
        config={config}
        active="printers"
        printersHref="#printers"
        submitHref="#submit"
        showAbout
      />
      <p className="hero-sub">{config.homeHeroBlurb}</p>
      <p className="hero-sub">{config.aboutBlurb}</p>
    </>
  );
}