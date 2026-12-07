import "server-only";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem } from "@/lib/problem";
import { requireSession } from "@/lib/require-session";

export async function POST() {
  const denied = await requireSession();
  if (denied) {
    return denied;
  }

  let result;
  try {
    result = await getBackendClient().POST("/v1/conversas", { cache: "no-store" });
  } catch (err) {
    console.error("POST /api/conversas: backend unreachable", err);
    return backendUnavailable();
  }

  const { data, error, response } = result;
  if (error) {
    return forwardProblem(error, response);
  }
  return Response.json(data, { status: response.status });
}
