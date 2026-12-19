// 后端接口封装：统一带 JWT、解析错误、处理 SSE 流。
export const BASE_URL = "http://127.0.0.1:8001";

const TOKEN_KEY = "rag_token";
const USER_KEY = "rag_user";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY) || "",
  set: (token, user) => {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
  },
  getUser: () => {
    try {
      return JSON.parse(localStorage.getItem(USER_KEY) || "null");
    } catch {
      return null;
    }
  },
  clear: () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function request(path, { method = "GET", body, form } = {}) {
  const headers = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;

  let payload;
  if (form) {
    payload = form; // FormData 由浏览器自动设置 Content-Type
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  const resp = await fetch(BASE_URL + path, { method, headers, body: payload });
  if (resp.status === 204) return null;

  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail =
      typeof data.detail === "string"
        ? data.detail
        : data.message || `请求失败（${resp.status}）`;
    if (resp.status === 401) tokenStore.clear();
    throw new ApiError(detail, resp.status);
  }
  return data;
}

export const api = {
  login: (username, password) =>
    request("/api/auth/login", { method: "POST", body: { username, password } }),
  register: (payload) => request("/api/auth/register", { method: "POST", body: payload }),
  me: () => request("/api/auth/me"),

  listKbs: () => request("/api/kbs"),
  createKb: (payload) => request("/api/kbs", { method: "POST", body: payload }),

  listDocs: (kbId) => request(`/api/kbs/${kbId}/documents`),
  uploadDoc: (kbId, file) => {
    const form = new FormData();
    form.append("file", file);
    return request(`/api/kbs/${kbId}/documents`, { method: "POST", form });
  },
  retryDoc: (docId) => request(`/api/documents/${docId}/retry`, { method: "POST" }),
  deleteDoc: (docId) => request(`/api/documents/${docId}`, { method: "DELETE" }),

  listConversations: (kbId) =>
    request(`/api/conversations${kbId ? `?kb_id=${kbId}` : ""}`),
  listMessages: (convId) => request(`/api/conversations/${convId}/messages`),
};

/**
 * 流式问答。onEvent 收到后端事件：
 * meta / citations / delta / done / error
 */
export async function streamChat({ kbId, message, conversationId, onEvent, signal }) {
  const resp = await fetch(BASE_URL + "/api/chat/stream", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${tokenStore.get()}`,
    },
    body: JSON.stringify({
      kb_id: kbId,
      message,
      conversation_id: conversationId,
    }),
    signal,
  });

  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    throw new ApiError(data.detail || `请求失败（${resp.status}）`, resp.status);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith("data:")) continue;
      const json = line.slice(5).trim();
      if (!json) continue;
      try {
        onEvent(JSON.parse(json));
      } catch {
        // 忽略不完整分片
      }
    }
  }
}
