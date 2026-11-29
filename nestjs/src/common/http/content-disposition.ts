/** Builds a safe `Content-Disposition` header value for file downloads. */
export function contentDisposition(fileName: string): string {
  const safeName = fileName.replace(/["\\\r\n]/g, '_');
  return `attachment; filename="${safeName}"`;
}
