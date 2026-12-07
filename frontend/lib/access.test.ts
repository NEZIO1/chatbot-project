import { describe, expect, it } from "vitest";
import { decideAccess, publicOrigin, safeCallbackUrl } from "./access";

describe("decideAccess: public paths", () => {
  it.each([
    "/entrar",
    "/entrar/",
    "/api/auth",
    "/api/auth/providers",
    "/api/auth/session",
    "/api/auth/callback/google",
    "/api/auth/signin/google",
    "/_next/static/chunks/app.js",
    "/_next/image",
    "/favicon.ico",
  ])("allows %s without a session", (pathname) => {
    expect(decideAccess(pathname, false)).toBe("allow");
  });
});

describe("decideAccess: protected paths without a valid session", () => {
  it("answers 401 for BFF routes", () => {
    expect(decideAccess("/api/conversas", false)).toBe("unauthorized");
    expect(decideAccess("/api/conversas/abc/mensagens", false)).toBe("unauthorized");
    expect(decideAccess("/api/cidades", false)).toBe("unauthorized");
    expect(decideAccess("/api", false)).toBe("unauthorized");
  });

  it("redirects pages to the login", () => {
    expect(decideAccess("/", false)).toBe("redirect-login");
    expect(decideAccess("/c/abc", false)).toBe("redirect-login");
  });

  it("does not treat look-alike prefixes as public", () => {
    expect(decideAccess("/api/authx", false)).toBe("unauthorized");
    expect(decideAccess("/api/auth-bypass/conversas", false)).toBe("unauthorized");
    expect(decideAccess("/api/auth%2F..%2Fconversas", false)).toBe("unauthorized");
    expect(decideAccess("/entrar-falso", false)).toBe("redirect-login");
    expect(decideAccess("/entrar/../c/abc", false)).toBe("redirect-login");
    expect(decideAccess("/_next/data/x.json", false)).toBe("redirect-login");
    expect(decideAccess("/favicon.ico.evil", false)).toBe("redirect-login");
  });

  it("does not let dot segments or encoded separators smuggle a path into a public prefix", () => {
    expect(decideAccess("/api/auth/../conversas", false)).toBe("unauthorized");
    expect(decideAccess("/api/auth/%2e%2e/conversas", false)).toBe("unauthorized");
    expect(decideAccess("/api/auth/%2Fconversas", false)).toBe("unauthorized");
    expect(decideAccess("/api/auth/..\\conversas", false)).toBe("unauthorized");
    expect(decideAccess("/_next/static/../../c/abc", false)).toBe("redirect-login");
  });
});

describe("decideAccess: with a valid session", () => {
  it("allows everything", () => {
    expect(decideAccess("/", true)).toBe("allow");
    expect(decideAccess("/c/abc", true)).toBe("allow");
    expect(decideAccess("/api/conversas", true)).toBe("allow");
    expect(decideAccess("/entrar", true)).toBe("allow");
  });
});

describe("safeCallbackUrl", () => {
  it("keeps same-origin relative paths, with query", () => {
    expect(safeCallbackUrl("/")).toBe("/");
    expect(safeCallbackUrl("/c/abc")).toBe("/c/abc");
    expect(safeCallbackUrl("/c/abc?q=oi%20mundo")).toBe("/c/abc?q=oi%20mundo");
  });

  it("falls back to / for anything that could leave the site", () => {
    expect(safeCallbackUrl("https://evil.example/x")).toBe("/");
    expect(safeCallbackUrl("//evil.example/x")).toBe("/");
    expect(safeCallbackUrl("/\\evil.example")).toBe("/");
    expect(safeCallbackUrl("evil.example")).toBe("/");
    expect(safeCallbackUrl("javascript:alert(1)")).toBe("/");
    expect(safeCallbackUrl("/ok\nSet-Cookie: x=1")).toBe("/");
  });

  it("falls back to / for missing or non-string values", () => {
    expect(safeCallbackUrl(undefined)).toBe("/");
    expect(safeCallbackUrl(null)).toBe("/");
    expect(safeCallbackUrl("")).toBe("/");
    expect(safeCallbackUrl(["/a", "/b"])).toBe("/");
  });
});

describe("publicOrigin", () => {
  const fallback = "http://0.0.0.0:8080";

  it("uses the forwarded host and protocol (Cloud Run)", () => {
    const headers = new Headers({
      host: "0.0.0.0:8080",
      "x-forwarded-proto": "https",
      "x-forwarded-host": "web.example.app",
    });
    expect(publicOrigin(headers, fallback)).toBe("https://web.example.app");
  });

  it("uses the Host header and the fallback protocol when nothing is forwarded", () => {
    expect(publicOrigin(new Headers({ host: "localhost:3100" }), "http://0.0.0.0:3100")).toBe(
      "http://localhost:3100",
    );
  });

  it("takes the first value of a comma-separated forwarded list", () => {
    const headers = new Headers({
      "x-forwarded-host": "a.example, b.internal",
      "x-forwarded-proto": "https, http",
    });
    expect(publicOrigin(headers, fallback)).toBe("https://a.example");
  });

  it("falls back when headers are missing, malformed or crafted", () => {
    expect(publicOrigin(new Headers(), fallback)).toBe(fallback);
    expect(publicOrigin(new Headers({ host: "evil.example/path" }), fallback)).toBe(fallback);
    expect(publicOrigin(new Headers({ host: "user@evil.example" }), fallback)).toBe(fallback);
    expect(
      publicOrigin(new Headers({ host: "a.example", "x-forwarded-proto": "javascript" }), fallback),
    ).toBe(fallback);
  });
});
