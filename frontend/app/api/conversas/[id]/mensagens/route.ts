import "server-only";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem, invalidBody, notFound } from "@/lib/problem";
import { isUuid } from "@/lib/uuid";
import type { components } from "@/lib/api-types";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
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

  let result;
  try {
    // F2 scope: always ask the backend for the plain JSON reply (Accept:
    // application/json) and relay status + body as-is. F4 will switch this
    // to Accept: text/event-stream and pipe the SSE body through as a
    // stream, without buffering it here.
    result = await getBackendClient().POST("/v1/conversas/{conversa_id}/mensagens", {
      params: { path: { conversa_id: id } },
      headers: { Accept: "application/json" },
      body,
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

  const { data, error, response } = result;
  if (error) {
    return forwardProblem(error, response);
  }
  return Response.json(data, { status: response.status });
}
