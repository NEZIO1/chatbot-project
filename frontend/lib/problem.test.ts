import { describe, expect, it } from "vitest";
import { backendUnavailable, forwardProblem, invalidBody, notFound, unauthorized } from "./problem";

async function readProblem(response: Response) {
  expect(response.headers.get("Content-Type")).toBe("application/problem+json");
  return response.json();
}

describe("notFound", () => {
  it("returns 404 with the given detail, in problem+json", async () => {
    const response = notFound("Conversa não encontrada.");
    expect(response.status).toBe(404);
    const body = await readProblem(response);
    expect(body).toEqual({
      type: "about:blank",
      title: "Not Found",
      status: 404,
      detail: "Conversa não encontrada.",
    });
  });
});

describe("unauthorized", () => {
  it("returns 401 with a Portuguese detail, in problem+json", async () => {
    const response = unauthorized();
    expect(response.status).toBe(401);
    const body = await readProblem(response);
    expect(body).toEqual({
      type: "about:blank",
      title: "Unauthorized",
      status: 401,
      detail: "Acesso restrito. Entre com a conta Google liberada para usar o chatbot.",
    });
  });
});

describe("invalidBody", () => {
  it("returns 422 with the given detail, in problem+json", async () => {
    const response = invalidBody("Corpo da requisição inválido.");
    expect(response.status).toBe(422);
    const body = await readProblem(response);
    expect(body.status).toBe(422);
    expect(body.detail).toBe("Corpo da requisição inválido.");
  });
});

describe("backendUnavailable", () => {
  it("returns 503 with a Portuguese detail, never the raw technical error", async () => {
    const response = backendUnavailable();
    expect(response.status).toBe(503);
    const body = await readProblem(response);
    expect(body.status).toBe(503);
    expect(body.detail).toMatch(/não foi possível falar com o servidor/i);
  });
});

describe("forwardProblem", () => {
  it("relays the backend's status and body as-is", async () => {
    const backendProblem = {
      type: "about:blank",
      title: "Not Found",
      status: 404,
      detail: "Conversa não encontrada.",
    };
    const backendResponse = new Response(null, { status: 404 });
    const response = forwardProblem(backendProblem, backendResponse);
    expect(response.status).toBe(404);
    const body = await readProblem(response);
    expect(body).toEqual(backendProblem);
  });

  it("relays Retry-After when the backend sent one (429)", async () => {
    const backendProblem = {
      type: "about:blank",
      title: "Too Many Requests",
      status: 429,
      detail: "Limite excedido.",
    };
    const backendResponse = new Response(null, {
      status: 429,
      headers: { "Retry-After": "7" },
    });
    const response = forwardProblem(backendProblem, backendResponse);
    expect(response.status).toBe(429);
    expect(response.headers.get("Retry-After")).toBe("7");
  });

  it("omits Retry-After when the backend didn't send one", async () => {
    const backendProblem = { type: "about:blank", title: "Not Found", status: 404 };
    const backendResponse = new Response(null, { status: 404 });
    const response = forwardProblem(backendProblem, backendResponse);
    expect(response.headers.get("Retry-After")).toBeNull();
  });

  it("synthesizes a Problema when the backend answered with a non-JSON body (e.g. an HTML error page)", async () => {
    const backendResponse = new Response(null, { status: 404, statusText: "Not Found" });
    const response = forwardProblem("<html>404 Not Found</html>", backendResponse);
    expect(response.status).toBe(404);
    const body = await readProblem(response);
    expect(body.status).toBe(404);
    expect(typeof body.detail).toBe("string");
    expect(body.detail.length).toBeGreaterThan(0);
  });
});
