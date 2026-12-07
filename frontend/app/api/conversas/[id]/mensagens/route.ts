import "server-only";
import { fetchBackendRaw } from "@/lib/backend";
import { backendUnavailable, forwardProblem, invalidBody, notFound } from "@/lib/problem";
import { isUuid } from "@/lib/uuid";
import type { components } from "@/lib/api-types";
import { requireSession } from "@/lib/require-session";

/**
 * Turns a non-2xx backend response into the BFF's own `Problema` response
 * (`lib/problem.ts`'s `forwardProblem`), reading the body by hand since this
 * route calls the backend with plain `fetch` (see `fetchBackendRaw`) instead
 * of `openapi-fetch`, which used to parse this for us in F2/F3. The backend
 * always answers errors with `application/problem+json`, but something in
 * front of it (a proxy's own error page) could answer with anything else —
 * `forwardProblem` already falls back to a synthesized `Problema` when the
 * body isn't the expected shape, same as before.
 */
async function relayProblem(backendResponse: Response): Promise<Response> {
  let body: unknown;
  try {
    body = await backendResponse.json();
  } catch {
    body = await backendResponse.text().catch(() => "");
  }
  return forwardProblem(body, backendResponse);
}

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const denied = await requireSession();
  if (denied) {
    return denied;
  }

  const { id } = await params;
  if (!isUuid(id)) {
    return notFound("Conversa não encontrada.");
  }

  let body: components["schemas"]["NovaMensagem"];
  try {
    body = await request.json();
  } catch {
    return invalidBody("Corpo da requisição inválido.");
  }

  let backendResponse: Response;
  try {
    // Accept: text/event-stream asks the backend to stream the agent's
    // reply (frontend/CLAUDE.md, "Streaming") instead of answering with one
    // JSON `Mensagem` once the agent finishes.
    backendResponse = await fetchBackendRaw(`/v1/conversas/${id}/mensagens`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify(body),
      // Lets the backend notice the browser disconnecting (e.g. tab closed)
      // and stop the agent instead of running to completion unobserved.
      signal: request.signal,
      cache: "no-store",
    });
  } catch (err) {
    // The visitor closing the tab aborts `request.signal`, which rejects this
    // fetch too — that's the disconnect propagating as designed, not the
    // backend being unreachable, so it doesn't belong in the error log.
    if (request.signal.aborted) {
      return backendUnavailable();
    }
    console.error(`POST /api/conversas/${id}/mensagens: backend unreachable`, err);
    return backendUnavailable();
  }

  if (!backendResponse.ok) {
    return relayProblem(backendResponse);
  }

  // Pipes `backendResponse.body` straight through as this route's own body,
  // without reading or buffering it: each chunk the backend writes reaches
  // the browser as soon as it arrives. An error that happens mid-stream
  // isn't a case this route can see coming — it travels inside the stream
  // itself, as an `error` event (frontend/CLAUDE.md, "Erros"), for
  // `lib/sse.ts` on the client to pick up.
  const headers = new Headers();
  const contentType = backendResponse.headers.get("Content-Type");
  if (contentType) {
    headers.set("Content-Type", contentType);
  }
  return new Response(backendResponse.body, {
    status: backendResponse.status,
    headers,
  });
}
