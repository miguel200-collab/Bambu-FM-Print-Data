"use client";

import { UploadForm } from "@/components/UploadForm";
import { PrinterGrid } from "@/components/PrinterGrid";
import { ConnectionPill } from "@/components/ConnectionPill";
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
        <span>Bambu Farm Manager</span>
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

      <section id="submit" className="section form-section">
        <div className="section-head">
          <div>
            <span className="section-index mono">[ 02 ]</span>
            <span className="section-title">Submit a print</span>
          </div>
          <span className="section-meta">.gcode.3mf only</span>
        </div>
        <p>
          Export the sliced file from Bambu Studio as{" "}
          <span className="mono">.gcode.3mf</span> (the bundled 3MF format),
          not plain <span className="mono">.gcode</span> or a{" "}
          <span className="mono">.3mf</span> model. The dedicated laptop will
          download it and archive it to the lab inbox — open Bambu Farm
          Manager on the laptop and upload it to a printer from there.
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
    </>
  );
}