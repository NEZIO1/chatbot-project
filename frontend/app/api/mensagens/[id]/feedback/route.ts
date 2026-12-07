import "server-only";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem, invalidBody, notFound } from "@/lib/problem";
import { isUuid } from "@/lib/uuid";
import type { components } from "@/lib/api-types";
import { requireSession } from "@/lib/require-session";

export async function POST(request: Request, { params }: { params: Promise<{ id: string }> }) {
  const denied = await requireSession();
  if (denied) {
    return denied;
  }

  const { id } = await params;
  if (!isUuid(id)) {
    return notFound("Mensagem não encontrada.");
  }

  let body: components["schemas"]["Feedback"];
  try {
    body = await request.json();
  } catch {
    return invalidBody("Corpo da requisição inválido.");
  }

  let result;
  try {
    result = await getBackendClient().POST("/v1/mensagens/{mensagem_id}/feedback", {
      params: { path: { mensagem_id: id } },
      body,
      cache: "no-store",
    });
  } catch (err) {
    console.error(`POST /api/mensagens/${id}/feedback: backend unreachable`, err);
    return backendUnavailable();
  }

  const { error, response } = result;
  if (error) {
    return forwardProblem(error, response);
  }
  return new Response(null, { status: response.status });
}
