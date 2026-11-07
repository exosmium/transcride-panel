/**
 * Minimal fetch wrapper for the Transcride backend.
 *
 * A single, dependency-free transport shared by every layer. Business
 * endpoints (upload / transcribe / history / …) live on the page that uses
 * them; this module only knows how to talk to the server and to surface
 * errors as :class:`ApiError`.
 */

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  const data = (await res.json().catch(() => ({}))) as T & { error?: string };
  if (!res.ok) {
    throw new ApiError(res.status, (data as { error?: string }).error ?? `HTTP ${res.status}`);
  }
  return data;
}
