import { describe, expect, it } from "vitest";
import { publicOrigin, safeCallbackUrl } from "./access";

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
