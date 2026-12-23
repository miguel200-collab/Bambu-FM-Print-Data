import { HomePageContent } from "@/components/HomePageContent";
import { PrinterStatusProvider } from "@/components/PrinterStatusProvider";
import { SiteTopbar } from "@/components/SiteTopbar";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export const dynamic = "force-dynamic";
export const revalidate = 0;

export default function Page() {
  const legal = getSiteLegalConfig();

  return (
    <>
      <SiteTopbar
        config={legal}
        active="printers"
        printersHref="#printers"
        submitHref="#submit"
        showAbout
      />

      <main className="page">
        <PrinterStatusProvider>
          <HomePageContent legal={legal} />
        </PrinterStatusProvider>
      </main>

      <a className="fab" href="#submit" aria-label="Submit a print" title="Submit a print">
        <span className="mono">&gt;_</span>
      </a>
    </>
  );
}