import { NextResponse } from "next/server";
import { mintUploadLabelToken } from "@/lib/uploadLabelToken";

export const runtime = "nodejs";

/** Mint a label token before a student upload; only returned to the uploader's browser. */
export async function POST() {
  return NextResponse.json({ label_token: mintUploadLabelToken() });
}