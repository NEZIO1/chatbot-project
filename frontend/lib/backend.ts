import "server-only";
import createClient, { type Client } from "openapi-fetch";
import type { paths } from "./api-types";

let client: Client<paths> | undefined;

/**
 * Typed HTTP client for the backend API, built from the generated
 * `paths` types (`lib/api-types.ts`) so every call is checked against the
 * contract at compile time.
 *
 * `import "server-only"` above makes the build fail if a client component
 * ever imports this module — that's what keeps `BACKEND_API_KEY` out of the
 * browser bundle.
 *
 * The client is built lazily, on first use, instead of at module load: that
 * way importing this file (which happens during `next build`, when
 * TypeScript resolves every route) never requires `BACKEND_URL` /
 * `BACKEND_API_KEY` to be set. They're only read when a route handler
 * actually calls the backend, at request time — matching how the same
 * built image is meant to run against different backends per environment.
 */
export function getBackendClient(): Client<paths> {
  if (client) {
    return client;
  }

  const baseUrl = process.env.BACKEND_URL;
  const apiKey = process.env.BACKEND_API_KEY;
  if (!baseUrl || !apiKey) {
    throw new Error("BACKEND_URL and BACKEND_API_KEY must be set");
  }

  client = createClient<paths>({
    baseUrl,
    headers: { Authorization: `Bearer ${apiKey}` },
  });
  return client;
}

function requireBackendConfig(): { baseUrl: string; apiKey: string } {
  const baseUrl = process.env.BACKEND_URL;
  const apiKey = process.env.BACKEND_API_KEY;
  if (!baseUrl || !apiKey) {
    throw new Error("BACKEND_URL and BACKEND_API_KEY must be set");
  }
  return { baseUrl, apiKey };
}

/**
 * Plain `fetch` to the backend, bypassing `openapi-fetch`. Only the SSE
 * route (`app/api/conversas/[id]/mensagens/route.ts`) uses this: `openapi-
 * fetch` decides how to read the body from the response's `Content-Type`
 * (`response.json()` for JSON, `response.text()` otherwise), and either way
 * that means reading the whole response into memory first. For
 * `text/event-stream` that would buffer the entire stream before the route
 * could forward a single byte — exactly the accumulation the BFF rule
 * forbids ("repasse o stream sem acumular"). A plain `fetch` call instead
 * hands back `response.body` as a live `ReadableStream`, which the route
 * pipes straight into its own `Response` as tokens arrive.
 *
 * Every other BFF route keeps using `getBackendClient()` above — this
 * exists only where the response body must stay a stream.
 */
export function fetchBackendRaw(path: string, init: RequestInit): Promise<Response> {
  const { baseUrl, apiKey } = requireBackendConfig();
  return fetch(new URL(path, baseUrl), {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${apiKey}` },
  });
}
