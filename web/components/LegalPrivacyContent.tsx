import type { SiteLegalConfig } from "@/lib/siteLegal";
import { formatLegalLastUpdated } from "@/lib/siteLegal";

export function LegalPrivacyContent({ config }: { config: SiteLegalConfig }) {
  const rulesOrg = config.organizationName;
  return (
    <article className="legal-doc">
      <h1 className="legal-title">Privacy</h1>
      <p className="legal-updated">{formatLegalLastUpdated(config)}</p>

      <p>
        This page describes how the {config.labDisplayName} Bambu Farm website and the lab&apos;s
        station laptop handle information when you submit prints or label how they turned out.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          <strong>{config.studentIdLabel}</strong> — asked when you upload a file and on the label
          page. It names your inbox folder on the lab laptop and ties uploads to your prints.
        </li>
        <li>
          <strong>Uploads</strong> — your <span className="mono">.gcode.3mf</span> file and its
          filename, plus your chosen target printer (or &quot;any free printer&quot;).
        </li>
        <li>
          <strong>Printer and print-job data</strong> — which printer ran the job, start and end
          times, status, temperatures, filament type, and similar telemetry the station records
          from the printers.
        </li>
        <li>
          <strong>Research labels</strong> — whether you mark a recent print as succeeded or failed
          on the label page (within the last 14 days).
        </li>
        <li>
          <strong>Slicer settings and file features</strong> — values extracted from archived
          upload files (for example layer height and material settings embedded in the slice).
        </li>
        <li>
          <strong>Design grouping and file hashes</strong> — SHA-256 hashes of archived files and
          design-family groupings derived from those files for research matching.
        </li>
        <li>
          <strong>Optional print-finished email</strong> — if enabled in the future, a single email
          to an address like{" "}
          <span className="mono">
            &lt;{config.studentIdLabel.toLowerCase()}&gt;@{config.printFinishedEmailDomain}
          </span>{" "}
          with a link to label your print. This feature is <strong>off by default</strong> and is not
          sent today.
        </li>
      </ul>

      <h2>Why we use it</h2>
      <p>
        To run the print queue (routing files to the inbox and matching jobs to uploads) and for{" "}
        {config.labShortName} research on print outcomes and failures.
      </p>

      <h2>Where it is stored</h2>
      <p>
        When you upload, the file goes briefly to private {config.blobHostingProviderName} Blob storage.
        The {config.labShortName} station laptop downloads it, saves a copy under your{" "}
        {config.studentIdLabel} folder on that laptop, and removes the blob from{" "}
        {config.blobHostingProviderName} after the station saves it (deletes are retried if a delete
        fails). Ongoing records (uploads, print jobs, and labels) live in a SQLite database on the
        same dedicated station laptop — not on the public website.
      </p>
      <p>
        The station runs a scheduled backup of the database (and mirrors upload archives into the
        backup destination). That destination may use {config.backupSyncProviderNames} to a{" "}
        {config.labShortName}-controlled cloud backup.
      </p>

      <h2>Who can see it</h2>
      <p>
        {config.labShortName} staff and researchers working on the farm and related studies. Station
        logs can include file paths that contain {config.studentIdLabel}s. We do not sell your data.
        We do not share it outside {rulesOrg} except with service providers needed to run the site
        (for example {config.blobHostingProviderName} for hosting and blob upload,{" "}
        {config.backupSyncProviderNames} for off-laptop backups, and {config.optionalEmailProviderName}{" "}
        if optional print-finished email is enabled).
      </p>

      <h2>Deletion</h2>
      <p>
        You can ask {config.labShortName} staff to delete your folder of archived files on the station
        laptop. Email <span className="mono">{config.contactEmail}</span> with your{" "}
        {config.studentIdLabel} and what you want removed.
      </p>
      <p>
        Scheduled backups additively mirror the upload archive into the backup destination — they do
        not delete files from the backup when a file is removed on the laptop. An older backup copy
        can remain until someone removes it from the backup manually.
      </p>

      {config.institutionPrivacyUrl ? (
        <>
          <h2>{rulesOrg} privacy</h2>
          <p>
            This site is operated as part of {rulesOrg}. See {rulesOrg}&apos;s privacy statement:{" "}
            <a href={config.institutionPrivacyUrl}>{config.institutionPrivacyUrl}</a>.
          </p>
        </>
      ) : null}

      <h2>Questions</h2>
      <p>
        Contact {config.labShortName} at <span className="mono">{config.contactEmail}</span>.
      </p>

      <p className="legal-credit">
        Wording adapted from{" "}
        <a href="https://github.com/basecamp/policies">Basecamp&apos;s open policy templates</a> (CC
        BY 4.0).
      </p>
    </article>
  );
}