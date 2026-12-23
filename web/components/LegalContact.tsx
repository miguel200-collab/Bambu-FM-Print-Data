import type { SiteLegalConfig } from "@/lib/siteLegal";

export function PrivacyDeletionContact({ config }: { config: SiteLegalConfig }) {
  if (config.contactEmail) {
    return (
      <p>
        You can ask {config.labShortName} staff to delete your folder of archived files on the
        station laptop. Email{" "}
        <a href={`mailto:${config.contactEmail}`}>{config.contactEmail}</a> with your{" "}
        {config.studentIdLabel} and what you want removed.
      </p>
    );
  }
  return (
    <p>
      You can ask {config.labShortName} staff in person at the lab to delete your folder of archived
      files on the station laptop. Tell them your {config.studentIdLabel} and what you want removed.
    </p>
  );
}

export function PrivacyQuestionsContact({ config }: { config: SiteLegalConfig }) {
  if (config.contactEmail) {
    return (
      <p>
        Questions? Email <a href={`mailto:${config.contactEmail}`}>{config.contactEmail}</a>.
      </p>
    );
  }
  return <p>Questions? Ask {config.labShortName} staff in person at the lab.</p>;
}