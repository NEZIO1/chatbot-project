const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * Checks whether `value` has the shape of a UUID (any version) — the same
 * `format: uuid` the contract uses for every path id (`conversa_id`,
 * `trecho_id`, `mensagem_id`).
 *
 * BFF routes must call this on every `[id]` segment before using it to
 * build the backend URL. An id that fails this check never reaches the
 * backend — the route answers 404 itself. This is what stops path
 * traversal through the id (e.g. `..%2F..%2Fadmin`): such a value is never
 * UUID-shaped, so it never gets concatenated into the backend request path.
 */
export function isUuid(value: string): boolean {
  return UUID_PATTERN.test(value);
}
