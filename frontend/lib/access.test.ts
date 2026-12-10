import { describe, expect, it } from "vitest";
import { safeCallbackUrl } from "./access";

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
