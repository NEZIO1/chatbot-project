import { describe, expect, it } from "vitest";
import { isUuid } from "./uuid";

describe("isUuid", () => {
  it("accepts a lowercase UUID", () => {
    expect(isUuid("7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f")).toBe(true);
  });

  it("accepts an uppercase UUID", () => {
    expect(isUuid("7F1C2A9E-1B2D-4C3E-9F00-1A2B3C4D5E6F")).toBe(true);
  });

  it("rejects a plain word", () => {
    expect(isUuid("nao-e-uuid")).toBe(false);
  });

  it("rejects an empty string", () => {
    expect(isUuid("")).toBe(false);
  });

  it("rejects a path traversal attempt", () => {
    expect(isUuid("..%2F..%2Fadmin")).toBe(false);
    expect(isUuid("../../etc/passwd")).toBe(false);
  });

  it("rejects a UUID missing a group", () => {
    expect(isUuid("7f1c2a9e-1b2d-4c3e-9f00")).toBe(false);
  });

  it("rejects a UUID with extra characters appended", () => {
    expect(isUuid("7f1c2a9e-1b2d-4c3e-9f00-1a2b3c4d5e6f/extra")).toBe(false);
  });

  it("rejects a UUID with the wrong group lengths", () => {
    expect(isUuid("7f1c2a9e-1b2d-4c3-9f00-1a2b3c4d5e6f")).toBe(false);
  });

  it("rejects non-hex characters in a UUID-shaped string", () => {
    expect(isUuid("zzzzzzzz-1b2d-4c3e-9f00-1a2b3c4d5e6f")).toBe(false);
  });
});
