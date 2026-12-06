import { describe, expect, it } from "vitest";
import { describeApiError } from "./api-error";

function problemResponse(
  status: number,
  body: Record<string, unknown> | null,
  headers?: Record<string, string>,
): Response {
  return new Response(body === null ? "" : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/problem+json", ...headers },
  });
}

describe("describeApiError", () => {
  it("returns the detail as-is when the backend sent one", async () => {
    const response = problemResponse(404, {
      type: "about:blank",
      title: "Not Found",
      status: 404,
      detail: "Conversa não encontrada.",
    });
    await expect(describeApiError(response)).resolves.toBe("Conversa não encontrada.");
  });

  it("falls back to a generic Portuguese message when detail is missing, never 'undefined'", async () => {
    const response = problemResponse(500, { type: "about:blank", title: "Error", status: 500 });
    const message = await describeApiError(response);
    expect(message).not.toMatch(/undefined/i);
    expect(message.length).toBeGreaterThan(0);
  });

  it("falls back to a generic message when the body isn't even JSON", async () => {
    const response = new Response("<html>oops</html>", { status: 502 });
    const message = await describeApiError(response);
    expect(message).not.toMatch(/undefined/i);
    expect(message.length).toBeGreaterThan(0);
  });

  it("on 429, says how many seconds to wait based on Retry-After", async () => {
    const response = problemResponse(
      429,
      { type: "about:blank", title: "Too Many Requests", status: 429, detail: "Limite excedido." },
      { "Retry-After": "7" },
    );
    const message = await describeApiError(response);
    expect(message).toContain("Limite excedido.");
    expect(message).toContain("7 segundos");
  });

  it("on 429 without Retry-After, still gives a sensible message instead of crashing", async () => {
    const response = problemResponse(429, {
      type: "about:blank",
      title: "Too Many Requests",
      status: 429,
    });
    const message = await describeApiError(response);
    expect(message.length).toBeGreaterThan(0);
    expect(message).not.toMatch(/undefined/i);
  });

  it("uses singular 'segundo' for a 1-second wait", async () => {
    const response = problemResponse(
      429,
      { type: "about:blank", title: "Too Many Requests", status: 429 },
      { "Retry-After": "1" },
    );
    const message = await describeApiError(response);
    expect(message).toContain("1 segundo");
    expect(message).not.toContain("1 segundos");
  });
});
