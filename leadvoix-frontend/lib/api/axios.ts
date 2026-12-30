import axios from "axios";
import { tokenStorage } from "@/lib/api/tokenStorage";

const apiBaseUrl =
  process.env.NEXT_PUBLIC_VERCEL_GIT_COMMIT_REF === "staging"
    ? "https://leadvoix-backend-staging.onrender.com"
    : process.env.NEXT_PUBLIC_API_URL;

const api = axios.create({
  baseURL: apiBaseUrl,
  headers: {
    "Content-Type": "application/json",
  },
  timeout: 30000,
});

api.interceptors.request.use(
  (config) => {
    const token = tokenStorage.getToken();

    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }

    return config;
  },
  (error) => Promise.reject(error)
);

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      tokenStorage.removeToken();

      if (typeof window !== "undefined") {
        window.location.href = "/login";
      }
    }

    return Promise.reject(error);
  }
);

export default api;