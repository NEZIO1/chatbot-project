import { describeApiError } from "./api-error";
import type { Conversa, ConversaResumo, Mensagem } from "./types";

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
 * `POST /api/conversas/{id}/mensagens` — asks a question and gets the
 * assistant's full reply back as one JSON object (no streaming in F3).
 */
export function sendMessage(id: string, conteudo: string): Promise<Mensagem> {
  return requestJson<Mensagem>(`/api/conversas/${id}/mensagens`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conteudo }),
  });
}
