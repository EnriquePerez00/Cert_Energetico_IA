// Cliente HTTP same-origin con credentials para el backend FastAPI
const API_URL = import.meta.env.VITE_API_URL || "";

export async function apiCall<T>(
  path: string,
  options?: RequestInit
): Promise<T> {
  const url = API_URL ? `${API_URL}${path}` : path;
  const response = await fetch(url, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
    ...options,
  });

  if (!response.ok) {
    const error = await response.text();
    throw new Error(`API error: ${response.status} - ${error}`);
  }

  return response.json() as Promise<T>;
}

export async function apiGet<T>(path: string): Promise<T> {
  return apiCall<T>(path, { method: "GET" });
}

export async function apiPost<T>(path: string, data?: unknown): Promise<T> {
  return apiCall<T>(path, {
    method: "POST",
    body: data ? JSON.stringify(data) : undefined,
  });
}
