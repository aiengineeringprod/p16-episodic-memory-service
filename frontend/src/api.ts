import type { ApiError } from "./types";

export class ApiFailure extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string;

  constructor(status: number, code: string, message: string, requestId: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

/** Parses the shared error envelope. Falls back to a fixed message when the body is not JSON. */
export function parseFailure(status: number, body: unknown): ApiFailure {
  const envelope = body as Partial<ApiError> | null;
  const code = envelope?.error?.code ?? `HTTP_${status}`;
  const message = envelope?.error?.message ?? "The service returned an unexpected response.";
  return new ApiFailure(status, code, message, envelope?.request_id ?? "unknown");
}

export function newIdempotencyKey(): string {
  return `ui-${crypto.randomUUID()}`;
}

/** Calls the API with the caller's key in memory only. Never persisted to browser storage. */
export async function apiCall<T>(
  apiKey: string,
  path: string,
  init: { method?: string; body?: unknown; idempotencyKey?: string } = {},
): Promise<{ status: number; data: T }> {
  const headers: Record<string, string> = { "X-API-Key": apiKey };
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (init.idempotencyKey) headers["Idempotency-Key"] = init.idempotencyKey;
  const response = await fetch(path, {
    method: init.method ?? "GET",
    headers,
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  });
  const data = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) throw parseFailure(response.status, data);
  return { status: response.status, data: data as T };
}
