/** Shared multipart/JSON field transforms for campaign DTOs. */

export function trimString(value: unknown): unknown {
  return typeof value === 'string' ? value.trim() : value;
}

/**
 * Accepts either a native JSON array or a multipart JSON-encoded string.
 * Invalid JSON is returned as-is so the DTO validators reject it.
 */
export function parseJsonArray(value: unknown): unknown {
  if (typeof value !== 'string') {
    return value;
  }

  const trimmed = value.trim();

  if (trimmed === '') {
    return [];
  }

  try {
    return JSON.parse(trimmed) as unknown;
  } catch {
    return value;
  }
}

/**
 * Parses an integer sent as a multipart string. Empty strings become `null`
 * so nullable fields can be cleared and required fields fail integer
 * validation with a specific message.
 */
export function parseNullableInt(value: unknown): unknown {
  if (value === undefined || value === null) {
    return value;
  }

  if (typeof value !== 'string') {
    return value;
  }

  const trimmed = value.trim();

  if (trimmed === '') {
    return null;
  }

  const parsed = Number(trimmed);
  return Number.isNaN(parsed) ? value : parsed;
}

/** Trims strings and maps empty strings to `null` (used to clear fields). */
export function parseNullableString(value: unknown): unknown {
  if (value === undefined || value === null) {
    return value;
  }

  if (typeof value !== 'string') {
    return value;
  }

  const trimmed = value.trim();
  return trimmed === '' ? null : trimmed;
}

export function parseBooleanFlag(value: unknown): unknown {
  if (typeof value === 'boolean') {
    return value;
  }

  if (typeof value === 'number') {
    return value === 1;
  }

  if (typeof value === 'string') {
    const normalized = value.trim().toLowerCase();
    return normalized === 'true' || normalized === '1';
  }

  return value;
}
