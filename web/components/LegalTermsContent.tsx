import type { SiteLegalConfig } from "@/lib/siteLegal";
import { formatLegalLastUpdated } from "@/lib/siteLegal";

export function LegalTermsContent({ config }: { config: SiteLegalConfig }) {
  const rulesLabel = `${config.labShortName} and ${config.organizationName}`;
  return (
    <article className="legal-doc">
      <h1 className="legal-title">Terms of use</h1>
      <p className="legal-updated">{formatLegalLastUpdated(config)}</p>

      <p>
        The {config.labDisplayName} Bambu Farm site helps {config.audienceDescription} submit sliced
        prints and see printer status. By using it, you agree to the following.
      </p>

      <ul>
        <li>
          The service is provided <strong>as-is</strong>. We do not guarantee that a print will
          finish successfully, finish on time, or match your expectations.
        </li>
        <li>
          {config.labShortName} staff may <strong>refuse, cancel, reorder, or remove</strong> prints
          to keep the farm running fairly and safely.
        </li>
        <li>
          Upload only designs you have the <strong>right to print</strong>. Do not submit
          others&apos; work without permission, prohibited content, or files you do not understand.
        </li>
        <li>
          Follow <strong>{rulesLabel} rules</strong> for the lab, equipment, and acceptable use.
        </li>
        <li>
          {config.labShortName} is <strong>not responsible</strong> for failed prints, material used,
          or lost or corrupted files — including during upload, transfer, or storage on the station
          laptop.
        </li>
      </ul>

      {config.showUploadResearchNotice ? (
        <p>
          Uploading a file also means you agree your print data may be used for {config.labShortName}{" "}
          research, as described on the <a href="/privacy">Privacy</a> page.
        </p>
      ) : null}

      <p className="legal-credit">
        Wording adapted from{" "}
        <a href="https://github.com/Automattic/legalmattic">Automattic Legalmattic</a> (CC BY-SA 4.0).
      </p>
    </article>
  );
}