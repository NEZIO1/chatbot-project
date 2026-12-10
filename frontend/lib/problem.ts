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

/**
 * 401 problem+json for "no session" / "email no longer on the allowlist".
 * Not called by anything right now: the chat is open, so neither `proxy.ts`
 * nor the BFF routes gate on a session anymore (frontend/CLAUDE.md, "Acesso
 * ao site"). Left here, alongside the other small problem builders in this
 * file, in case a future gated feature needs it again.
 */
export function unauthorized(): Response {
  return problem(
    401,
    "Unauthorized",
    "Acesso restrito. Entre com a conta Google liberada para usar o chatbot.",
  );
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

function isProblema(value: unknown): value is Problema {
  return (
    typeof value === "object" &&
    value !== null &&
    "type" in value &&
    "title" in value &&
    "status" in value
  );
}

/**
 * Relays a Problem Details error that the backend itself returned (e.g. 404
 * conversa inexistente, 422 pergunta inválida, 429 limite excedido) as-is:
 * same status, same body, and the `Retry-After` header when present.
 *
 * `backendProblem` isn't always a parsed `Problema`: something in front of
 * the backend (Google's own 404 page for a path ending in "z", a proxy
 * error page) can answer with HTML or plain text instead of
 * `application/problem+json`. `openapi-fetch` then hands back that body as
 * a plain string. Forwarding it as-is would give the frontend a `problem+json`
 * response whose `detail` field doesn't exist, so it falls back to a
 * synthesized `Problema` with the same status instead.
 */
export function forwardProblem(backendProblem: unknown, backendResponse: Response): Response {
  const headers = new Headers({ "Content-Type": PROBLEM_CONTENT_TYPE });
  const retryAfter = backendResponse.headers.get("Retry-After");
  if (retryAfter !== null) {
    headers.set("Retry-After", retryAfter);
  }

  const body: Problema = isProblema(backendProblem)
    ? backendProblem
    : {
        type: "about:blank",
        title: backendResponse.statusText || "Error",
        status: backendResponse.status,
        detail: "Não foi possível falar com o servidor agora. Tente novamente em alguns instantes.",
      };

  return new Response(JSON.stringify(body), {
    status: backendResponse.status,
    headers,
  });
}
