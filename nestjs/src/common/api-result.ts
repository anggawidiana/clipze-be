export type ApiMeta = Record<string, unknown>;

/**
 * Wraps a controller payload that carries metadata (for example pagination).
 * The global response interceptor turns it into `{ success, data, meta }`.
 */
export class ApiResult<T> {
  constructor(
    readonly data: T,
    readonly meta: ApiMeta | null = null,
  ) {}

  static withMeta<T>(data: T, meta: ApiMeta): ApiResult<T> {
    return new ApiResult(data, meta);
  }
}
