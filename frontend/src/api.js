import axios from "axios";

const rawBase = (
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  (typeof window !== 'undefined' && window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1'
    ? 'https://mteja-ai-upyg.onrender.com'
    : 'http://127.0.0.1:8000')
).replace(/\/$/, '');

const api = axios.create({
  baseURL: rawBase,
});

export function apiPath(path) {
  const p = path.startsWith('/') ? path : `/${path}`;
  // If base already ends with /api or /api/v1, avoid double-prefixing.
  if (rawBase.endsWith('/api/v1') && p.startsWith('/v1/')) return p.replace(/^\/v1/, '');
  if (rawBase.endsWith('/api') && p.startsWith('/api/')) return p.replace(/^\/api/, '');
  if (!rawBase.endsWith('/api') && !rawBase.endsWith('/api/v1') && p.startsWith('/v1/')) return `/api${p}`;
  return p;
}

// Ongeza token kila request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// Kama token imeisha → toa na rudisha login
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem("access_token");
      window.location.href = "/login"; // badilisha path yako ya login
    }
    return Promise.reject(error);
  }
);

export default api;
export async function apiGet(path) {
  const res = await api.get(apiPath(path));
  return res.data;
}

export async function apiPost(path, body) {
  const res = await api.post(apiPath(path), body);
  return res.data;
}

export async function apiPatch(path, body) {
  const res = await api.patch(apiPath(path), body);
  return res.data;
}

export async function apiDelete(path) {
  const res = await api.delete(apiPath(path));
  return res.data;
}
