import { createParser } from "eventsource-parser";
import type { components } from "./api-types";

/**
 * Discriminated union of every event the backend can send over the SSE
 * stream (`frontend/CLAUDE.md`, "Streaming"), built from the contract's
 * generated schemas instead of hand-written fields.
 *
 * `EventoErro` is `Problema` (`contracts/openapi.yaml`), which has its own
 * `type` field (the RFC 9457 `"about:blank"`). That collides with the
 * discriminant key used here, so the error variant omits it — the screen
 * only ever reads `detail`/`status` off an error event, never that RFC
 * field, and keeping it would force `type` to the impossible intersection
 * of `"error"` and `string`.
 */
export type SseEvent =
  | ({ type: "tool_call" } & components["schemas"]["EventoToolCall"])
  | ({ type: "token" } & components["schemas"]["EventoToken"])
  | ({ type: "citation" } & components["schemas"]["EventoCitation"])
  | ({ type: "done" } & components["schemas"]["EventoDone"])
  | ({ type: "error" } & Omit<components["schemas"]["EventoErro"], "type">);

const EVENT_NAMES = ["tool_call", "token", "citation", "done", "error"] as const;

function isKnownEventName(name: string | undefined): name is SseEvent["type"] {
  return EVENT_NAMES.includes(name as SseEvent["type"]);
}

function toSseEvent(eventName: string | undefined, data: string): SseEvent | null {
  if (!isKnownEventName(eventName)) {
    return null;
  }
  // Spread before setting `type`: the parsed JSON itself might carry a
  // `type` field (the `EventoErro`/`Problema` case above), and the
  // discriminant here must win over it.
  return { ...JSON.parse(data), type: eventName } as SseEvent;
}

/**
 * Feeds raw SSE text to a parser that calls `onEvent` once per complete
 * event, typed and ready to use. Built on `eventsource-parser`
 * (`frontend/CLAUDE.md`, "Bibliotecas liberadas") instead of a hand-rolled
 * parser: correctly handling an event split across two `feed` calls, or
 * several events in one call, is exactly what that library is for — see
 * `lib/sse.test.ts` for both cases.
 *
 * Returned separately from `readSseStream` below so the chunk-splitting
 * logic can be exercised directly with plain strings in tests, without
 * going through a `ReadableStream`.
 */
export function createSseEventParser(onEvent: (event: SseEvent) => void): {
  feed: (chunk: string) => void;
} {
  const parser = createParser({
    onEvent(message) {
      const event = toSseEvent(message.event, message.data);
      if (event) {
        onEvent(event);
      }
    },
  });
  return { feed: (chunk: string) => parser.feed(chunk) };
}

/**
 * Reads a `ReadableStream<Uint8Array>` — the body of the fetch response from
 * `POST /api/conversas/{id}/mensagens` when it streams — decoding it and
 * calling `onEvent` for each SSE event, in order, as it arrives. Resolves
 * once the stream ends, whether it ended with a `done` event, an `error`
 * event (HTTP 200 either way — the backend only uses the status line for
 * errors that happen before the stream starts), or just the connection
 * closing.
 */
export async function readSseStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: SseEvent) => void,
): Promise<void> {
  const decoder = new TextDecoder();
  const parser = createSseEventParser(onEvent);
  const reader = body.getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) {
        return;
      }
      parser.feed(decoder.decode(value, { stream: true }));
    }
  } finally {
    reader.releaseLock();
  }
}
