// /api/upload — client-side upload route for student submissions.
//
// Uses Vercel Blob's `handleUpload` to issue short-lived client tokens so the
// browser uploads the .gcode.3mf file directly to Vercel Blob — the file never
// passes through this function, so Vercel's 4.5 MB serverless body limit does
// not apply. When the upload completes, Vercel Blob calls back into this route
// (onUploadCompleted), and we best-effort POST {pathname, downloadUrl} to the
// dedicated laptop's /api/blob-webhook (over the Cloudflare Tunnel) so it
// downloads the blob immediately — webhook-driven, no polling.
//
// The notify step is best-effort: if the laptop/tunnel is unreachable the blob
// still sits safely in Blob, and the laptop's startup catch-up list will grab
// it the next time it boots. A failed notify never fails the student's upload.

import { NextResponse } from "next/server";
import { handleUpload, type HandleUploadBody } from "@vercel/blob/client";
import { EXPORT_HINT, isAllowedFilename, parsePathname } from "@/lib/blob";
import {
  isUploadLabelToken,
  labelTokenFromClientPayload,
  mintUploadLabelToken,
} from "@/lib/uploadLabelToken";

export const runtime = "nodejs";

const MAX_SIZE = 250 * 1024 * 1024; // 250 MB cap

async function notifyStation(
  pathname: string,
  url: string,
  downloadUrl?: string,
  labelToken?: string,
): Promise<void> {
  const stationApiUrl = process.env.STATION_API_URL;
  if (!stationApiUrl) {
    // No station configured yet — blob stays in Blob until the laptop catches up.
    return;
  }
  const endpoint = `${stationApiUrl.replace(/\/$/, "")}/api/blob-webhook`;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const body: Record<string, string> = { pathname, url };
    if (downloadUrl) body.downloadUrl = downloadUrl;
    if (labelToken) body.label_token = labelToken;
    const resp = await fetch(endpoint, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-station-key": process.env.STATION_WEBHOOK_SECRET ?? "",
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    if (!resp.ok) {
      console.warn(`station notify returned HTTP ${resp.status} for ${pathname}`);
    }
  } catch (err) {
    // Tunnel down / laptop offline — not fatal. Blob is buffered in Blob.
    console.warn("station notify failed (will catch up on startup):", err);
  } finally {
    clearTimeout(timeout);
  }
}

export async function POST(req: Request) {
  let body: HandleUploadBody;
  try {
    body = (await req.json()) as HandleUploadBody;
  } catch {
    return NextResponse.json({ error: "Invalid request." }, { status: 400 });
  }
  let issuedLabelToken: string | null = null;

  try {
    const result = await handleUpload({
      body,
      request: req,
      onBeforeGenerateToken: async (pathname, clientPayload, _multipart) => {
        const parsed = parsePathname(pathname);
        if (!parsed || !parsed.name || parsed.name === "anon") {
          throw new Error("Name is required.");
        }
        if (!isAllowedFilename(parsed.file)) {
          throw new Error(`File must be a sliced .gcode.3mf. ${EXPORT_HINT}`);
        }
        const fromClient = labelTokenFromClientPayload(clientPayload);
        const labelToken = fromClient ?? mintUploadLabelToken();
        issuedLabelToken = labelToken;
        return {
          maximumSizeInBytes: MAX_SIZE,
          addRandomSuffix: true,
          allowOverwrite: false,
          tokenPayload: JSON.stringify({ label_token: labelToken }),
        };
      },
      onUploadCompleted: async ({ blob, tokenPayload }) => {
        let labelToken: string | undefined;
        if (tokenPayload) {
          try {
            const raw = JSON.parse(tokenPayload) as { label_token?: unknown };
            if (isUploadLabelToken(raw.label_token)) labelToken = raw.label_token;
          } catch {
            /* ignore */
          }
        }
        await notifyStation(blob.pathname, blob.url, blob.downloadUrl, labelToken);
      },
    });

    if (result.type === "blob.generate-client-token" && issuedLabelToken) {
      return NextResponse.json({ ...result, label_token: issuedLabelToken });
    }
    return NextResponse.json(result);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Failed to handle upload.";
    return NextResponse.json({ ok: false, error: message }, { status: 400 });
  }
}