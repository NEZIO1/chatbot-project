import "server-only";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem } from "@/lib/problem";

export async function GET() {
  let result;
  try {
    result = await getBackendClient().GET("/v1/cidades", { cache: "no-store" });
  } catch (err) {
    console.error("GET /api/cidades: backend unreachable", err);
    return backendUnavailable();
  }

  const { data, error, response } = result;
  if (error) {
    return forwardProblem(error, response);
  }
  return Response.json(data, { status: response.status });
}
