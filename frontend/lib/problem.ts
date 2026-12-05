import type { components } from "./api-types";

type Problema = components["schemas"]["Problema"];

const PROBLEM_CONTENT_TYPE = "application/problem+json";

/**
 * Builds a Problem Details (RFC 9457) response synthesized by the BFF route
 * itself — not one forwarded from the backend. Used only for errors the
 * route detects before (or without ever) calling the backend: an invalid
 * `[id]`, a malformed request body, or the backend being unreachable. The
 * shape matches the contract's `Problema` schema so the frontend can treat
 * every error the same way, regardless of where it came from.
 */
function problem(status: number, title: string, detail: string): Response {
  const body: Problema = { type: "about:blank", title, status, detail };
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": PROBLEM_CONTENT_TYPE },
  });
}

/** 404 for a path `[id]` that isn't UUID-shaped — the backend is never called. */
export function notFound(detail: string): Response {
  return problem(404, "Not Found", detail);
}

/** 422 for a request body the route can't even parse as JSON. */
export function invalidBody(detail: string): Response {
  return problem(422, "Unprocessable Entity", detail);
}

/**
 * 503 for when the backend doesn't respond at all (network error, wrong
 * URL, service down) — as opposed to the backend responding with its own
 * HTTP error, which `forwardProblem` relays instead. The technical error
 * belongs in the server log (the caller's `console.error`), never in this
 * response body.
 */
export function backendUnavailable(): Response {
  return problem(
    503,
    "Service Unavailable",
    "Não foi possível falar com o servidor agora. Tente novamente em alguns instantes.",
  );
}

/**
 * Relays a Problem Details error that the backend itself returned (e.g. 404
 * conversa inexistente, 422 pergunta inválida, 429 limite excedido) as-is:
 * same status, same body, and the `Retry-After` header when present.
 */
export function forwardProblem(backendProblem: unknown, backendResponse: Response): Response {
  const headers = new Headers({ "Content-Type": PROBLEM_CONTENT_TYPE });
  const retryAfter = backendResponse.headers.get("Retry-After");
  if (retryAfter !== null) {
    headers.set("Retry-After", retryAfter);
  }
  return new Response(JSON.stringify(backendProblem), {
    status: backendResponse.status,
    headers,
  });
}
