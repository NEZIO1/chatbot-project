import { describe, expect, it } from "vitest";
import { countCharacters } from "./characters";

describe("countCharacters", () => {
  it("trims whitespace from both ends before counting", () => {
    expect(countCharacters("  olá  ")).toBe(3);
  });

  it("counts a plain question the same as .length when there's no astral emoji", () => {
    const text = "Qual a maior licitação?";
    expect(countCharacters(text)).toBe(text.length);
  });

  it("counts an emoji as 1 character, not 2 (unlike .length)", () => {
    const text = "olá 😀";
    expect(text.length).toBe(6); // the emoji takes 2 UTF-16 code units
    expect(countCharacters(text)).toBe(5);
  });

  it("returns 0 for an empty or whitespace-only string", () => {
    expect(countCharacters("")).toBe(0);
    expect(countCharacters("   ")).toBe(0);
  });
});
