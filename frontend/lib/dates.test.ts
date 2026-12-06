import { describe, expect, it } from "vitest";
import { formatDateOnlyBR } from "./dates";

describe("formatDateOnlyBR", () => {
  it("formats an ISO date-only string as dd/mm/aaaa", () => {
    expect(formatDateOnlyBR("2026-10-14")).toBe("14/10/2026");
  });

  it("does not shift the day near a UTC-midnight boundary (no Date involved)", () => {
    // The whole point of slicing instead of using `Date` is that this
    // never goes through a timezone conversion that could roll the day
    // back, the way `new Date("2026-01-01")` would under America/Sao_Paulo.
    expect(formatDateOnlyBR("2026-01-01")).toBe("01/01/2026");
  });

  it("returns the input unchanged if it isn't a plain date string", () => {
    expect(formatDateOnlyBR("not-a-date")).toBe("not-a-date");
  });
});
