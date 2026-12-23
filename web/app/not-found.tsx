import type { Metadata } from "next";
import Link from "next/link";
import { getSiteLegalConfig } from "@/lib/siteLegal";

export function generateMetadata(): Metadata {
  const c = getSiteLegalConfig();
  return { title: c.notFoundTitle };
}

export default function NotFound() {
  return (
    <main className="page legal-page">
      <h1 className="legal-title">Page not found</h1>
      <p>
        <Link href="/">Return to the printer dashboard</Link>.
      </p>
    </main>
  );
}