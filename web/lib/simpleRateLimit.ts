// simpleRateLimit.ts — in-memory per-process rate limiter for Vercel routes.
// Good enough for NetID request endpoints; resets on cold starts.

export interface RateLimitBucket {
  count: number;
  resetAt: number;
}

export type RateLimitStore = Map<string, RateLimitBucket>;

export function consumeRateLimit(
  store: RateLimitStore,
  key: string,
  limit: number,
  windowMs: number,
  now: number = Date.now(),
): boolean {
  if (limit <= 0) return true;
  const bucket = store.get(key);
  if (!bucket || now >= bucket.resetAt) {
    store.set(key, { count: 1, resetAt: now + windowMs });
    return true;
  }
  if (bucket.count >= limit) return false;
  bucket.count += 1;
  return true;
}

export function clientIp(req: Request): string {
  const forwarded = req.headers.get("x-forwarded-for");
  if (forwarded) return forwarded.split(",")[0]?.trim() || "unknown";
  return req.headers.get("x-real-ip")?.trim() || "unknown";
}