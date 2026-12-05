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
