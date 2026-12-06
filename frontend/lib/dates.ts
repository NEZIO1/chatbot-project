/**
 * Formats a date-only string (`"2026-10-14"`, no time, as used by `Cidade.
 * ultimo_diario` and `Citacao.data`) as dd/mm/aaaa, without letting the
 * browser's timezone shift the day.
 *
 * `new Date("2026-10-14")` parses the text as UTC midnight. Formatting that
 * with a Brasília (UTC-3) clock reads it as 13/10 — the day before
 * (`frontend/CLAUDE.md`, "Datas"). Slicing the ISO string directly avoids
 * `Date` entirely, so there's no timezone to get wrong.
 */
const DATE_ONLY_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

export function formatDateOnlyBR(isoDate: string): string {
  const match = DATE_ONLY_PATTERN.exec(isoDate);
  if (!match) {
    return isoDate;
  }
  const [, year, month, day] = match;
  return `${day}/${month}/${year}`;
}
