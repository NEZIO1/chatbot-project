import { describe, expect, it } from "vitest";
import { citationsByNumber, linkifyCitations, parseCiteHref } from "./citations";
import type { Citacao } from "./types";

function citacao(n: number): Citacao {
  return {
    n,
    trecho_id: `00000000-0000-0000-0000-00000000000${n}`,
    cidade: "Contagem",
    data: "2026-10-14",
    url_pdf: `https://example.org/diario-${n}.pdf`,
  };
}

describe("linkifyCitations", () => {
  it("turns [n] into a markdown link when n has a matching citation", () => {
    const citations = citationsByNumber([citacao(1)]);
    expect(linkifyCitations("Houve licitação [1] no mês.", citations)).toBe(
      "Houve licitação [1](#cite-1) no mês.",
    );
  });

  it("leaves [n] as plain text when there is no matching citation", () => {
    const citations = citationsByNumber([citacao(1)]);
    expect(linkifyCitations("Veja o trecho [2] a seguir.", citations)).toBe(
      "Veja o trecho [2] a seguir.",
    );
  });

  it("leaves every [n] as plain text when there are no citations at all", () => {
    expect(linkifyCitations("Nada citado [1] aqui.", new Map())).toBe("Nada citado [1] aqui.");
  });

  it("rewrites multiple citations in the same text, skipping the ones without a match", () => {
    const citations = citationsByNumber([citacao(1), citacao(3)]);
    const text = "Primeiro [1], depois [2] e por fim [3].";
    expect(linkifyCitations(text, citations)).toBe(
      "Primeiro [1](#cite-1), depois [2] e por fim [3](#cite-3).",
    );
  });
});

describe("parseCiteHref", () => {
  it("extracts n from a #cite-n href", () => {
    expect(parseCiteHref("#cite-3")).toBe(3);
  });

  it("returns null for a href that isn't the #cite-n shape", () => {
    expect(parseCiteHref("https://example.org/x.pdf")).toBeNull();
    expect(parseCiteHref("#outra-coisa")).toBeNull();
  });

  it("returns null when there is no href at all", () => {
    expect(parseCiteHref(undefined)).toBeNull();
  });
});

describe("citationsByNumber", () => {
  it("indexes citations by their n", () => {
    const map = citationsByNumber([citacao(2), citacao(1)]);
    expect(map.get(1)?.trecho_id).toBe(citacao(1).trecho_id);
    expect(map.get(2)?.trecho_id).toBe(citacao(2).trecho_id);
    expect(map.get(3)).toBeUndefined();
  });
});
