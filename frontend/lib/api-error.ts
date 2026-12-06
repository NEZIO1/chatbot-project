const GENERIC_MESSAGE = "Algo deu errado. Tente novamente em alguns instantes.";
const RATE_LIMIT_MESSAGE = "Limite de perguntas atingido.";

/**
 * Turns an error `Response` from one of our own `/api/...` BFF routes into a
 * message ready to show on screen, in Portuguese.
 *
 * Every BFF error is `application/problem+json` (`frontend/CLAUDE.md`,
 * "Erros"), whose `detail` already comes in Portuguese and can go straight
 * to the user. This function never surfaces `undefined` or raw JSON: a
 * missing or unreadable `detail` falls back to a generic sentence. On 429 it
 * also reads the `Retry-After` header (seconds) and says how long to wait.
 */
export async function describeApiError(response: Response): Promise<string> {
  const detail = await readDetail(response);

  if (response.status === 429) {
    return describeRateLimit(response, detail);
  }

  return detail ?? GENERIC_MESSAGE;
}

function describeRateLimit(response: Response, detail: string | undefined): string {
  const seconds = parseRetryAfter(response.headers.get("Retry-After"));
  const prefix = detail ?? RATE_LIMIT_MESSAGE;

  if (seconds === null) {
    return `${prefix} Espere um pouco antes de tentar de novo.`;
  }
  const unidade = seconds === 1 ? "segundo" : "segundos";
  return `${prefix} Espere ${seconds} ${unidade} antes de tentar de novo.`;
}

function parseRetryAfter(value: string | null): number | null {
  if (value === null) {
    return null;
  }
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0 ? Math.round(seconds) : null;
}

async function readDetail(response: Response): Promise<string | undefined> {
  try {
    const body: unknown = await response.json();
    if (
      typeof body === "object" &&
      body !== null &&
      "detail" in body &&
      typeof (body as { detail?: unknown }).detail === "string" &&
      (body as { detail: string }).detail.length > 0
    ) {
      return (body as { detail: string }).detail;
    }
    return undefined;
  } catch {
    // The body wasn't JSON at all (e.g. an HTML error page from something in
    // front of the server) — fall back to the generic message instead of
    // throwing out of an error-handling path.
    return undefined;
  }
}
