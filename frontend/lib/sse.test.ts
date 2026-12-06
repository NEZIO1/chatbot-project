import { describe, expect, it } from "vitest";
import { createSseEventParser, readSseStream, type SseEvent } from "./sse";

describe("createSseEventParser", () => {
  it("parses an event split across two feed() calls into a single event", () => {
    const events: SseEvent[] = [];
    const parser = createSseEventParser((event) => events.push(event));

    // The "á" lands in the second chunk, right in the middle of the data
    // line — the kind of split a `ReadableStream` chunk boundary can cause.
    parser.feed('event: token\ndata: {"texto": "Boa t');
    expect(events).toHaveLength(0); // nothing yet: the event isn't complete

    parser.feed('arde"}\n\n');
    expect(events).toEqual([{ type: "token", texto: "Boa tarde" }]);
  });

  it("parses several events delivered in a single feed() call", () => {
    const events: SseEvent[] = [];
    const parser = createSseEventParser((event) => events.push(event));

    parser.feed(
      [
        "event: tool_call",
        'data: {"ferramenta": "buscar_trechos", "argumentos": {"cidade": "contagem"}}',
        "",
        "event: token",
        'data: {"texto": "A "}',
        "",
        "event: token",
        'data: {"texto": "resposta."}',
        "",
        "",
      ].join("\n"),
    );

    expect(events).toEqual([
      { type: "tool_call", ferramenta: "buscar_trechos", argumentos: { cidade: "contagem" } },
      { type: "token", texto: "A " },
      { type: "token", texto: "resposta." },
    ]);
  });

  it("parses a citation event", () => {
    const events: SseEvent[] = [];
    const parser = createSseEventParser((event) => events.push(event));

    parser.feed(
      "event: citation\n" +
        'data: {"n": 1, "trecho_id": "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f", "cidade": "Contagem", "data": "2026-10-14", "url_pdf": "https://example.org/x.pdf"}\n\n',
    );

    expect(events).toEqual([
      {
        type: "citation",
        n: 1,
        trecho_id: "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f",
        cidade: "Contagem",
        data: "2026-10-14",
        url_pdf: "https://example.org/x.pdf",
      },
    ]);
  });

  it("parses an error event that interrupts the stream after some tokens, keeping `detail` and `status`", () => {
    const events: SseEvent[] = [];
    const parser = createSseEventParser((event) => events.push(event));

    parser.feed('event: token\ndata: {"texto": "Olá"}\n\n');
    parser.feed(
      'event: error\ndata: {"type": "about:blank", "title": "Service Unavailable", "status": 503, "detail": "O modelo está indisponível. Tente de novo."}\n\n',
    );

    expect(events).toEqual([
      { type: "token", texto: "Olá" },
      {
        type: "error",
        title: "Service Unavailable",
        status: 503,
        detail: "O modelo está indisponível. Tente de novo.",
      },
    ]);
    // The discriminant wins over the `Problema` payload's own `type` field.
    expect(events[1]?.type).toBe("error");
  });

  it("ignores an event name outside the contract's five, instead of throwing", () => {
    const events: SseEvent[] = [];
    const parser = createSseEventParser((event) => events.push(event));

    parser.feed('event: keep-alive\ndata: {}\n\n');
    parser.feed('event: token\ndata: {"texto": "ok"}\n\n');

    expect(events).toEqual([{ type: "token", texto: "ok" }]);
  });
});

describe("readSseStream", () => {
  it("decodes a real ReadableStream<Uint8Array>, including a multi-byte UTF-8 character split across chunks", async () => {
    const encoder = new TextEncoder();
    const prefix = 'event: token\ndata: {"texto": "';
    const full = encoder.encode(`${prefix}ótimo"}\n\n`);
    // "ó" is 2 UTF-8 bytes; split 1 byte into it, so neither chunk holds a
    // complete character on its own — `TextDecoder`'s `{ stream: true }`
    // mode (used in `readSseStream`) is what keeps that half-byte buffered
    // instead of emitting a replacement character.
    const splitAt = encoder.encode(prefix).length + 1;
    const chunks = [full.slice(0, splitAt), full.slice(splitAt)];

    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(chunk);
        }
        controller.close();
      },
    });

    const events: SseEvent[] = [];
    await readSseStream(stream, (event) => events.push(event));

    expect(events).toEqual([{ type: "token", texto: "ótimo" }]);
  });
});
