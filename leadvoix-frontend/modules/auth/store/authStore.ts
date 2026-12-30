import { create } from "zustand";
import { tokenStorage, decodeJwtPayload } from "@/lib/api/tokenStorage";
import { AuthState, User } from "../types/auth.types";

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  accessToken: null,
  isAuthenticated: false,
  isHydrated: false,

  setUser: (user: User) => {
    tokenStorage.setUser(user);
    set({
      user,
      isAuthenticated: !!get().accessToken,
    });
  },

  setAccessToken: (token: string) => {
    tokenStorage.setToken(token);
    set({
      accessToken: token,
      isAuthenticated: !!token,
    });
  },

  login: (user: User, token: string) => {
    tokenStorage.setToken(token);
    tokenStorage.setUser(user);
    set({
      user,
      accessToken: token,
      isAuthenticated: true,
      isHydrated: true,
    });
  },

  logout: () => {
    tokenStorage.clear();
    set({
      user: null,
      accessToken: null,
      isAuthenticated: false,
      isHydrated: true,
    });
  },

  hydrate: () => {
    if (typeof window === "undefined") return;

    const token = tokenStorage.getToken();
    if (!token) {
      set({
        user: null,
        accessToken: null,
        isAuthenticated: false,
        isHydrated: true,
      });
      return;
    }

    const payload = decodeJwtPayload(token);
    // Check if token has expired
    if (
      payload &&
      typeof payload.exp === "number" &&
      Date.now() >= payload.exp * 1000
    ) {
      tokenStorage.clear();
      set({
        user: null,
        accessToken: null,
        isAuthenticated: false,
        isHydrated: true,
      });
      return;
    }

    const rawSub = payload?.sub;
    const tokenUserId =
      typeof rawSub === "string" && /^\d+$/.test(rawSub)
        ? Number(rawSub)
        : typeof rawSub === "number" && Number.isInteger(rawSub) && rawSub > 0
          ? rawSub
          : null;

    if (tokenUserId === null || tokenUserId <= 0) {
      tokenStorage.clear();
      set({
        user: null,
        accessToken: null,
        isAuthenticated: false,
        isHydrated: true,
      });
      return;
    }

    let user = tokenStorage.getUser();
    if (user && user.id !== tokenUserId) {
      // Discard stale profile whose ID does not match the access token subject
      tokenStorage.removeUser();
      user = null;
    }

    set({
      user,
      accessToken: token,
      isAuthenticated: Boolean(token),
      isHydrated: true,
    });
  },
}));

// Hydrate store immediately in the browser
if (typeof window !== "undefined") {
  useAuthStore.getState().hydrate();
}
