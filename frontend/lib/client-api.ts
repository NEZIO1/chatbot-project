import { describeApiError } from "./api-error";
import { readSseStream, type SseEvent } from "./sse";
import type { Conversa, ConversaResumo, Feedback, Trecho } from "./types";

/**
 * Thrown by every function in this module. `message` is already the
 * Portuguese, ready-for-the-screen text from `lib/api-error.ts` (or a
 * generic fallback for a network failure) — callers can show `err.message`
 * directly without inspecting the error further.
 *
 * This file has no `import "server-only"`: unlike `lib/backend.ts`, it runs
 * in the browser and only ever talks to our own `/api/...` BFF routes, never
 * to the backend directly.
 */
export class ApiError extends Error {}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: { Accept: "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError(
      "Não foi possível falar com o servidor agora. Verifique sua conexão e tente de novo.",
    );
  }

  if (!response.ok) {
    throw new ApiError(await describeApiError(response));
  }

  return (await response.json()) as T;
}

/** `POST /api/conversas` — creates a conversation, only ever on first send. */
export function createConversation(): Promise<ConversaResumo> {
  return requestJson<ConversaResumo>("/api/conversas", { method: "POST" });
}

/** `GET /api/conversas/{id}` — the full history, in chronological order. */
export function fetchConversation(id: string): Promise<Conversa> {
  return requestJson<Conversa>(`/api/conversas/${id}`, { method: "GET" });
}

/**
 * `POST /api/conversas/{id}/mensagens` — asks a question and streams the
 * assistant's reply. Calls `onEvent` once per SSE event
 * (`tool_call`/`token`/`citation`/`done`/`error`, in that order — `lib/
 * sse.ts`) as it arrives, and resolves once the stream ends, however it
 * ended: a `done` event, an `error` event, or just the connection closing.
 *
 * Throws `ApiError` only for a failure the BFF route reports as an HTTP
 * status *before* any streaming starts — 401/404/422/429/503
 * (`frontend/CLAUDE.md`, "Erros"). A failure *after* the stream starts never
 * throws: it arrives as an `error` event instead, for the caller's
 * `onEvent` to handle (the backend answers 200 either way, since the body
 * is already committed to streaming by then).
 */
export async function streamMessage(
  id: string,
  conteudo: string,
  onEvent: (event: SseEvent) => void,
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/conversas/${id}/mensagens`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ conteudo }),
    });
  } catch {
    throw new ApiError(
      "Não foi possível falar com o servidor agora. Verifique sua conexão e tente de novo.",
    );
  }

  if (!response.ok) {
    throw new ApiError(await describeApiError(response));
  }
  if (!response.body) {
    throw new ApiError("Não foi possível ler a resposta do servidor.");
  }
  await readSseStream(response.body, onEvent);
}

/** `GET /api/trechos/{id}` — the full excerpt text for the citation panel. */
export function fetchTrecho(id: string): Promise<Trecho> {
  return requestJson<Trecho>(`/api/trechos/${id}`, { method: "GET" });
}

/**
 * `POST /api/mensagens/{id}/feedback` — rates an assistant reply. The
 * route answers 204 No Content on success (`contracts/openapi.yaml`), so
 * this doesn't go through `requestJson`, which always parses a JSON body.
 */
export async function sendFeedback(id: string, nota: Feedback["nota"]): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`/api/mensagens/${id}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ nota } satisfies Feedback),
    });
  } catch {
    throw new ApiError(
      "Não foi possível falar com o servidor agora. Verifique sua conexão e tente de novo.",
    );
  }
  if (!response.ok) {
    throw new ApiError(await describeApiError(response));
  }
}
