/**
 * Counts characters the way the backend does, for the 1000-character limit
 * on a question (`frontend/CLAUDE.md`, "Limites"): trim the ends first, then
 * count Unicode code points via the spread operator instead of `.length`.
 *
 * `.length` counts UTF-16 code units, so an emoji outside the Basic
 * Multilingual Plane (e.g. "😀", U+1F600) counts as 2. Spreading a string
 * iterates by code point, giving 1 — matching Python's `len()`, which the
 * backend uses server-side.
 */
export function countCharacters(text: string): number {
  return [...text.trim()].length;
}
