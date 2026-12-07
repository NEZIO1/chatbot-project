import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getAllowedEmails,
  isAllowedEmail,
  isAllowedSession,
  parseAllowedEmails,
} from "./allowlist";

describe("parseAllowedEmails", () => {
  it("splits on commas, trims spaces and lowercases", () => {
    expect(parseAllowedEmails(" Ana@Example.com ,  bob@example.COM")).toEqual([
      "ana@example.com",
      "bob@example.com",
    ]);
  });

  it("drops empty entries", () => {
    expect(parseAllowedEmails(",a@example.com,, ,")).toEqual(["a@example.com"]);
  });

  it("returns an empty list for undefined, empty and blank input", () => {
    expect(parseAllowedEmails(undefined)).toEqual([]);
    expect(parseAllowedEmails("")).toEqual([]);
    expect(parseAllowedEmails("  , ,")).toEqual([]);
  });
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("getAllowedEmails", () => {
  it("reads ALLOWED_EMAILS at call time, not at import time", () => {
    vi.stubEnv("ALLOWED_EMAILS", "a@example.com");
    expect(getAllowedEmails()).toEqual(["a@example.com"]);
    vi.stubEnv("ALLOWED_EMAILS", "b@example.com");
    expect(getAllowedEmails()).toEqual(["b@example.com"]);
  });

  it("returns an empty list when the variable is missing", () => {
    vi.stubEnv("ALLOWED_EMAILS", undefined);
    expect(getAllowedEmails()).toEqual([]);
  });
});

describe("isAllowedEmail", () => {
  const list = ["ana@example.com", "bob@example.com"];

  it("accepts an email on the list", () => {
    expect(isAllowedEmail("ana@example.com", list)).toBe(true);
  });

  it("ignores casing and surrounding spaces of the candidate", () => {
    expect(isAllowedEmail("  ANA@Example.Com ", list)).toBe(true);
  });

  it("rejects an email that is not on the list", () => {
    expect(isAllowedEmail("eve@example.com", list)).toBe(false);
  });

  it("does not match by substring or by domain", () => {
    expect(isAllowedEmail("ana@example.com.evil.io", list)).toBe(false);
    expect(isAllowedEmail("xana@example.com", list)).toBe(false);
  });

  it("allows nobody when the list is empty (fail closed)", () => {
    expect(isAllowedEmail("ana@example.com", [])).toBe(false);
  });

  it("rejects a missing or blank email, even if the list has a blank entry", () => {
    expect(isAllowedEmail(undefined, list)).toBe(false);
    expect(isAllowedEmail(null, list)).toBe(false);
    expect(isAllowedEmail("   ", [""])).toBe(false);
  });

  it("uses ALLOWED_EMAILS by default and allows nobody when it is missing", () => {
    vi.stubEnv("ALLOWED_EMAILS", undefined);
    expect(isAllowedEmail("ana@example.com")).toBe(false);
    vi.stubEnv("ALLOWED_EMAILS", "Ana@Example.com");
    expect(isAllowedEmail("ana@example.com")).toBe(true);
  });
});

describe("isAllowedSession", () => {
  const list = ["ana@example.com"];

  it("accepts a session whose email is still on the list", () => {
    expect(isAllowedSession({ user: { email: "Ana@example.com" } }, list)).toBe(true);
  });

  it("rejects a session whose email was removed from the list", () => {
    expect(isAllowedSession({ user: { email: "bob@example.com" } }, list)).toBe(false);
  });

  it("rejects a missing session or a session without email", () => {
    expect(isAllowedSession(null, list)).toBe(false);
    expect(isAllowedSession(undefined, list)).toBe(false);
    expect(isAllowedSession({}, list)).toBe(false);
    expect(isAllowedSession({ user: {} }, list)).toBe(false);
  });
});
