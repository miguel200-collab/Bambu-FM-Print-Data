/**
 * Org-specific text for /privacy, /terms, footer, top bar, upload notice, and site metadata.
 * Forks: edit DEFAULT_SITE_LEGAL below, or override at deploy time via env vars.
 */

import type { Metadata } from "next";

export type SiteLegalConfig = {
  organizationName: string;
  labShortName: string;
  labDisplayName: string;
  audienceDescription: string;
  topbarBrandPrimary: string;
  topbarBrandSuffix: string;
  footerPrimary: string;
  footerSecondary: string;
  /** From SITE_CONTACT_EMAIL only; empty when unset. */
  contactEmail: string;
  institutionPrivacyUrl: string;
  accessibilityUrl: string;
  showUploadResearchNotice: boolean;
  legalLastUpdated: string;
  studentIdLabel: string;
  studentIdFieldHint: string;
  printFinishedEmailDomain: string;
  documentTitle: string;
  documentDescription: string;
  notFoundTitle: string;
  labelPageTitle: string;
  labelPageDescription: string;
  homeHeroBlurb: string;
  aboutBlurb: string;
  blobHostingProviderName: string;
  backupSyncProviderNames: string;
  optionalEmailProviderName: string;
  myPrintsPageTitle: string;
  myPrintsPageDescription: string;
  myPrintsRequestDescription: string;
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
  contactEmail: "",
  institutionPrivacyUrl: "https://privacy.cornell.edu/",
  accessibilityUrl: "https://accessibility.cornell.edu/",
  showUploadResearchNotice: true,
  legalLastUpdated: "December 23, 2026",
  studentIdLabel: "NetID",
  studentIdFieldHint: "Your Cornell NetID — used as your inbox folder name.",
  printFinishedEmailDomain: "cornell.edu",
  documentTitle: "MakerLAB // Cornell Tech — Bambu Farm",
  documentDescription:
    "Live printer status and student print submission for the Cornell Tech MakerLAB Bambu farm.",
  notFoundTitle: "Page not found — MakerLAB // Cornell Tech — Bambu Farm",
  labelPageTitle: "Label my print — MakerLAB // Cornell Tech",
  labelPageDescription: "Tell the MakerLAB how your print turned out.",
  homeHeroBlurb:
    "Live status from the MakerLAB Bambu fleet. Submit a sliced print from home and pick it up from the lab's upload inbox on the dedicated laptop.",
  aboutBlurb:
    "This dashboard is a custom monitor for the Cornell Tech MakerLAB Bambu fleet. It is separate from the official Bambu Farm Manager app that runs on the same laptop. Printer telemetry is read over MQTT; uploads flow through Vercel Blob to the lab's inbox.",
  blobHostingProviderName: "Vercel",
  backupSyncProviderNames: "OneDrive, Google Drive, or similar cloud sync",
  optionalEmailProviderName: "Resend",
  myPrintsPageTitle: "My prints — MakerLAB // Cornell Tech",
  myPrintsPageDescription: "Your private MakerLAB print history.",
  myPrintsRequestDescription: "Request a private link to your MakerLAB print history.",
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
    contactEmail: envStrPresent(env, "SITE_CONTACT_EMAIL", ""),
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
    studentIdFieldHint: envStr(env, "SITE_STUDENT_ID_FIELD_HINT", d.studentIdFieldHint),
    printFinishedEmailDomain: envStr(
      env,
      "SITE_PRINT_FINISHED_EMAIL_DOMAIN",
      d.printFinishedEmailDomain,
    ),
    documentTitle: envStr(env, "SITE_DOCUMENT_TITLE", d.documentTitle),
    documentDescription: envStr(env, "SITE_DOCUMENT_DESCRIPTION", d.documentDescription),
    notFoundTitle: envStr(env, "SITE_NOT_FOUND_TITLE", d.notFoundTitle),
    labelPageTitle: envStr(env, "SITE_LABEL_PAGE_TITLE", d.labelPageTitle),
    labelPageDescription: envStr(env, "SITE_LABEL_PAGE_DESCRIPTION", d.labelPageDescription),
    homeHeroBlurb: envStr(env, "SITE_HOME_HERO_BLURB", d.homeHeroBlurb),
    aboutBlurb: envStr(env, "SITE_ABOUT_BLURB", d.aboutBlurb),
    blobHostingProviderName: envStr(
      env,
      "SITE_BLOB_HOSTING_PROVIDER_NAME",
      d.blobHostingProviderName,
    ),
    backupSyncProviderNames: envStr(
      env,
      "SITE_BACKUP_SYNC_PROVIDER_NAMES",
      d.backupSyncProviderNames,
    ),
    optionalEmailProviderName: envStr(
      env,
      "SITE_OPTIONAL_EMAIL_PROVIDER_NAME",
      d.optionalEmailProviderName,
    ),
    myPrintsPageTitle: envStr(env, "SITE_MY_PRINTS_PAGE_TITLE", d.myPrintsPageTitle),
    myPrintsPageDescription: envStr(
      env,
      "SITE_MY_PRINTS_PAGE_DESCRIPTION",
      d.myPrintsPageDescription,
    ),
    myPrintsRequestDescription: envStr(
      env,
      "SITE_MY_PRINTS_REQUEST_DESCRIPTION",
      d.myPrintsRequestDescription,
    ),
  };
}

export function formatLegalLastUpdated(config: SiteLegalConfig): string {
  return `Last updated ${config.legalLastUpdated}`;
}

export function buildRootMetadata(env: EnvSource = process.env): Metadata {
  const c = getSiteLegalConfig(env);
  return {
    title: c.documentTitle,
    description: c.documentDescription,
  };
}

export function invalidStudentIdMessage(config: SiteLegalConfig): string {
  return `Enter a valid ${config.studentIdLabel}.`;
}

/** Neutral copy for POST /api/request-personal-link (also used as a client fallback). */
export function buildRequestLinkNeutralMessage(config: SiteLegalConfig): string {
  const local = config.studentIdLabel.toLowerCase();
  return (
    `If that ${config.studentIdLabel} has prints in our system, we sent a sign-in link to your ` +
    `${local}@${config.printFinishedEmailDomain} address when email delivery is configured. ` +
    `Check your inbox and spam folder. You can request a new link at any time.`
  );
}