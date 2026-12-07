import "server-only";
import { connection } from "next/server";
import { getBackendClient } from "@/lib/backend";
import { backendUnavailable, forwardProblem } from "@/lib/problem";
import { requireSession } from "@/lib/require-session";

export async function GET() {
  // This is the one GET route with no dynamic path segment, so with
  // cacheComponents enabled Next tries to prerender it at build time.
  // `connection()` marks it as request-time on purpose, instead of relying
  // on the build accidentally failing because BACKEND_URL isn't set yet.
  await connection();

  const denied = await requireSession();
  if (denied) {
    return denied;
  }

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
