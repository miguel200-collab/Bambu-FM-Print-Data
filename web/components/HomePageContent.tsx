"use client";

import { UploadForm } from "@/components/UploadForm";
import { PrinterGrid } from "@/components/PrinterGrid";
import { ConnectionPill } from "@/components/ConnectionPill";

export function HomePageContent() {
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
        <p className="hero-sub">
          Live status from the MakerLAB Bambu fleet. Submit a sliced print
          from home and pick it up from the lab&apos;s upload inbox on the
          dedicated laptop.
        </p>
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
        <UploadForm />
      </section>

      <section id="about" className="section">
        <div className="section-head">
          <div>
            <span className="section-index mono">[ 03 ]</span>
            <span className="section-title">About</span>
          </div>
        </div>
        <p className="hero-sub" style={{ maxWidth: 640 }}>
          This dashboard is a custom monitor for the Cornell Tech MakerLAB
          Bambu fleet. It is separate from the official Bambu Farm Manager
          app that runs on the same laptop. Printer telemetry is read over
          MQTT; uploads flow through Vercel Blob to the lab&apos;s inbox.
        </p>
      </section>

      <footer className="footer">
        <span>Cornell Tech MakerLAB</span>
        <span>Bambu Farm Dashboard</span>
      </footer>
    </>
  );
}