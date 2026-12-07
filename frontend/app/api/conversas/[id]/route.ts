import "server-only";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem, notFound } from "@/lib/problem";
import { isUuid } from "@/lib/uuid";
import { requireSession } from "@/lib/require-session";

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const denied = await requireSession();
  if (denied) {
    return denied;
  }

  const { id } = await params;
  if (!isUuid(id)) {
    return notFound("Conversa não encontrada.");
  }

  let result;
  try {
    result = await getBackendClient().GET("/v1/conversas/{conversa_id}", {
      params: { path: { conversa_id: id } },
      cache: "no-store",
    });
  } catch (err) {
    console.error(`GET /api/conversas/${id}: backend unreachable`, err);
    return backendUnavailable();
  }

  const { data, error, response } = result;
  if (error) {
    return forwardProblem(error, response);
  }
  return Response.json(data, { status: response.status });
}
