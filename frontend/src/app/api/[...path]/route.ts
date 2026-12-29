import { randomUUID } from "node:crypto";
import type { NextRequest } from "next/server";

// The browser only ever talks to this app. The API stays on the private network, and
// the session cookie stays first-party.
const FORWARDED = [
  "accept",
  "content-type",
  "cookie",
  "x-requested-with",
  "user-agent",
  // Signature on the email provider's webhooks. The API checks it.
  "svix-id",
  "svix-timestamp",
  "svix-signature",
];
const RETURNED = ["content-type", "content-disposition", "cache-control", "x-correlation-id"];
// Longer than the API's own limit for making a PDF.
const TIMEOUT_MS = 45_000;
const MAX_BODY_BYTES = 1_000_000;

async function forward(request: NextRequest): Promise<Response> {
  const origin = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";
  const target = new URL(request.nextUrl.pathname + request.nextUrl.search, origin);
  const headers = new Headers();
  for (const name of FORWARDED) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  // Set by Fly's edge, so visitors can't fake it. Renamed because the proxy in front of the
  // API may overwrite the original. An "x-client-ip" sent by a visitor is never forwarded.
  const clientIp = request.headers.get("fly-client-ip");
  if (clientIp) headers.set("x-client-ip", clientIp);
  if (Number(request.headers.get("content-length") ?? 0) > MAX_BODY_BYTES) {
    return new Response(null, { status: 413 });
  }
  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? await request.arrayBuffer() : undefined,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    const reply = new Headers();
    for (const name of RETURNED) {
      const value = upstream.headers.get(name);
      if (value) reply.set(name, value);
    }
    for (const cookie of upstream.headers.getSetCookie()) reply.append("set-cookie", cookie);
    return new Response(upstream.body, { status: upstream.status, headers: reply });
  } catch (cause) {
    const correlationId = `web_${randomUUID()}`;
    console.error(
      JSON.stringify({
        level: "ERROR",
        message: "api unreachable",
        correlation_id: correlationId,
        // A client's link is their password, so it stays out of the logs.
        path: request.nextUrl.pathname.replace(/^(\/api\/public\/proposals\/).*/, "$1[token]"),
        reason: cause instanceof Error ? cause.name : "unknown",
      }),
    );
    return Response.json(
      {
        error: {
          code: "API_UNREACHABLE",
          stage: "gateway",
          message: "We can't reach the server right now. Nothing you typed is lost. Try again.",
          correlation_id: correlationId,
          proposal_id: null,
          retryable: true,
          timestamp: new Date().toISOString(),
        },
      },
      { status: 502 },
    );
  }
}

export { forward as GET, forward as POST, forward as PUT };
