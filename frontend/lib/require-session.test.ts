import { beforeEach, describe, expect, it, vi } from "vitest";

const authMock = vi.fn();
const getBackendClientMock = vi.fn();
const fetchBackendRawMock = vi.fn();

// `server-only` throws outside a server bundle, and the real Auth.js needs
// cookies and env: both are replaced so only our own logic runs.
vi.mock("server-only", () => ({}));
vi.mock("@/auth", () => ({ auth: authMock }));
vi.mock("@/lib/backend", () => ({
  getBackendClient: getBackendClientMock,
  fetchBackendRaw: fetchBackendRawMock,
}));

const { requireSession } = await import("./require-session");
const { POST: createConversation } = await import("../app/api/conversas/route");
const { POST: sendMessage } = await import("../app/api/conversas/[id]/mensagens/route");

const ID = "7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f";

beforeEach(() => {
  vi.unstubAllEnvs();
  vi.stubEnv("ALLOWED_EMAILS", "ana@example.com");
  authMock.mockReset();
  getBackendClientMock.mockReset();
  fetchBackendRawMock.mockReset();
});

describe("requireSession", () => {
  it("lets an allowed email through", async () => {
    authMock.mockResolvedValue({ user: { email: "Ana@Example.com" } });
    expect(await requireSession()).toBeNull();
  });

  it.each([
    ["no session", null],
    ["a session without email", { user: {} }],
    ["an email removed from the list", { user: { email: "bob@example.com" } }],
  ])("answers 401 problem+json for %s", async (_label, session) => {
    authMock.mockResolvedValue(session);
    const response = await requireSession();
    expect(response?.status).toBe(401);
    expect(response?.headers.get("Content-Type")).toBe("application/problem+json");
    expect((await response?.json()).detail).toMatch(/Acesso restrito/);
  });

  it("answers 401 for everybody when ALLOWED_EMAILS is missing (fail closed)", async () => {
    vi.stubEnv("ALLOWED_EMAILS", undefined);
    authMock.mockResolvedValue({ user: { email: "ana@example.com" } });
    expect((await requireSession())?.status).toBe(401);
  });
});

describe("BFF routes without a valid session", () => {
  beforeEach(() => {
    authMock.mockResolvedValue(null);
  });

  it("POST /api/conversas answers 401 without calling the backend", async () => {
    const response = await createConversation();
    expect(response.status).toBe(401);
    expect(getBackendClientMock).not.toHaveBeenCalled();
  });

  it("POST /api/conversas/[id]/mensagens answers 401 without calling the backend", async () => {
    const request = new Request(`http://localhost/api/conversas/${ID}/mensagens`, {
      method: "POST",
      body: JSON.stringify({ pergunta: "oi" }),
    });
    const response = await sendMessage(request, { params: Promise.resolve({ id: ID }) });
    expect(response.status).toBe(401);
    expect(fetchBackendRawMock).not.toHaveBeenCalled();
  });
});
