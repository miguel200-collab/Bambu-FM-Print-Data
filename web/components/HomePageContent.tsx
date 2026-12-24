"use client";

import { UploadForm } from "@/components/UploadForm";
import { PrinterGrid } from "@/components/PrinterGrid";
import { ConnectionPill } from "@/components/ConnectionPill";
import { Reveal } from "@/components/Reveal";
import type { SiteLegalConfig } from "@/lib/siteLegal";

interface Props {
  legal: SiteLegalConfig;
}

export function HomePageContent({ legal }: Props) {
  return (
    <>
      <div className="subhead">
        <ConnectionPill />
        <span className="sep">{"//"}</span>
        <span>Bambu Farm</span>
        <span className="sep">{"//"}</span>
        <span>Roosevelt Island, NYC</span>
      </div>

      <section className="hero">
        <h1 className="hero-title">
          <span className="plus">+</span>PRINTERS <span className="dim">{"// FARM"}</span>
        </h1>
        <p className="hero-sub">{legal.homeHeroBlurb}</p>
      </section>

      <PrinterGrid />

      <Reveal>
        <section id="submit" className="section form-section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 02 ]</span>
              <span className="section-title">Submit a print</span>
            </div>
            <span className="section-meta">.gcode.3mf only</span>
          </div>
          <p>
            Upload your sliced <span className="mono">.gcode.3mf</span>, then head
            to the lab and start it from the station laptop in Bambu Farm Manager.
          </p>
          <UploadForm
            uploadLegal={{
              showUploadResearchNotice: legal.showUploadResearchNotice,
              labShortName: legal.labShortName,
              studentIdLabel: legal.studentIdLabel,
              studentIdFieldHint: legal.studentIdFieldHint,
            }}
          />
        </section>
      </Reveal>

      <Reveal>
        <section id="about" className="section">
          <div className="section-head">
            <div>
              <span className="section-index mono">[ 03 ]</span>
              <span className="section-title">About</span>
            </div>
          </div>
          <p className="hero-sub" style={{ maxWidth: 640 }}>
            {legal.aboutBlurb}
          </p>
        </section>
      </Reveal>
    </>
  );
}
