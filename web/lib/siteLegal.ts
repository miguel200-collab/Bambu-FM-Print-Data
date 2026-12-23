/**
 * Org-specific text for /privacy, /terms, footer, top bar, and upload notice.
 * Forks: edit DEFAULT_SITE_LEGAL below, or override at deploy time via env vars.
 */

export type SiteLegalConfig = {
  organizationName: string;
  labShortName: string;
  labDisplayName: string;
  audienceDescription: string;
  topbarBrandPrimary: string;
  topbarBrandSuffix: string;
  footerPrimary: string;
  footerSecondary: string;
  contactEmail: string;
  institutionPrivacyUrl: string;
  accessibilityUrl: string;
  showUploadResearchNotice: boolean;
  legalLastUpdated: string;
  studentIdLabel: string;
  /** Domain for optional print-finished email (e.g. campus ID @ this domain). */
  printFinishedEmailDomain: string;
};

/** Cornell Tech MakerLAB — this deployment's defaults. */
export const DEFAULT_SITE_LEGAL: SiteLegalConfig = {
  organizationName: "Cornell",
  labShortName: "MakerLAB",
  labDisplayName: "Cornell Tech MakerLAB",
  audienceDescription: "Cornell Tech students",
  topbarBrandPrimary: "MAKERLAB",
  topbarBrandSuffix: "CORNELL TECH",
  footerPrimary: "Cornell Tech MakerLAB",
  footerSecondary: "Bambu Farm Dashboard",
  contactEmail: "[MakerLAB contact email]",
  institutionPrivacyUrl: "https://privacy.cornell.edu/",
  accessibilityUrl: "https://accessibility.cornell.edu/",
  showUploadResearchNotice: true,
  legalLastUpdated: "December 23, 2026",
  studentIdLabel: "NetID",
  printFinishedEmailDomain: "cornell.edu",
};

type EnvSource = Record<string, string | undefined>;

/** Env var missing → fallback. Env var present (even empty) → use trimmed value. */
function envStrPresent(env: EnvSource, key: string, fallback: string): string {
  if (!Object.prototype.hasOwnProperty.call(env, key) || env[key] === undefined) {
    return fallback;
  }
  return env[key]!.trim();
}

function envStr(env: EnvSource, key: string, fallback: string): string {
  const v = envStrPresent(env, key, fallback);
  return v.length > 0 ? v : fallback;
}

function envBool(env: EnvSource, key: string, fallback: boolean): boolean {
  const v = env[key]?.trim().toLowerCase();
  if (v === undefined || v === "") return fallback;
  if (v === "true" || v === "1" || v === "yes") return true;
  if (v === "false" || v === "0" || v === "no") return false;
  return fallback;
}

/** Resolved config: env overrides (when set), else {@link DEFAULT_SITE_LEGAL}. */
export function getSiteLegalConfig(env: EnvSource = process.env): SiteLegalConfig {
  const d = DEFAULT_SITE_LEGAL;
  return {
    organizationName: envStr(env, "SITE_ORGANIZATION_NAME", d.organizationName),
    labShortName: envStr(env, "SITE_LAB_SHORT_NAME", d.labShortName),
    labDisplayName: envStr(env, "SITE_LAB_DISPLAY_NAME", d.labDisplayName),
    audienceDescription: envStr(env, "SITE_AUDIENCE_DESCRIPTION", d.audienceDescription),
    topbarBrandPrimary: envStr(env, "SITE_TOPBAR_BRAND_PRIMARY", d.topbarBrandPrimary),
    topbarBrandSuffix: envStrPresent(env, "SITE_TOPBAR_BRAND_SUFFIX", d.topbarBrandSuffix),
    footerPrimary: envStr(env, "SITE_FOOTER_PRIMARY", d.footerPrimary),
    footerSecondary: envStr(env, "SITE_FOOTER_SECONDARY", d.footerSecondary),
    contactEmail: envStr(env, "SITE_CONTACT_EMAIL", d.contactEmail),
    institutionPrivacyUrl: envStrPresent(
      env,
      "SITE_INSTITUTION_PRIVACY_URL",
      d.institutionPrivacyUrl,
    ),
    accessibilityUrl: envStrPresent(env, "SITE_ACCESSIBILITY_URL", d.accessibilityUrl),
    showUploadResearchNotice: envBool(
      env,
      "SITE_SHOW_UPLOAD_RESEARCH_NOTICE",
      d.showUploadResearchNotice,
    ),
    legalLastUpdated: envStr(env, "SITE_LEGAL_LAST_UPDATED", d.legalLastUpdated),
    studentIdLabel: envStr(env, "SITE_STUDENT_ID_LABEL", d.studentIdLabel),
    printFinishedEmailDomain: envStr(
      env,
      "SITE_PRINT_FINISHED_EMAIL_DOMAIN",
      d.printFinishedEmailDomain,
    ),
  };
}

export function formatLegalLastUpdated(config: SiteLegalConfig): string {
  return `Last updated ${config.legalLastUpdated}`;
}