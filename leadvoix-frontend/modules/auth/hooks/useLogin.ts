"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";

import { getMe, login as loginApi } from "../api/authApi";
import { useAuthStore } from "../store/authStore";
import { getSafeRedirectUrl, tokenStorage } from "@/lib/api/tokenStorage";
import { LoginRequest, User } from "../types/auth.types";

interface LoginResult {
  accessToken: string;
  user: User;
}

export const useLogin = () => {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();

  const loginAction = useAuthStore((state) => state.login);
  const logoutAction = useAuthStore((state) => state.logout);

  return useMutation<LoginResult, unknown, LoginRequest>({
    mutationFn: async (data: LoginRequest) => {
      const auth = await loginApi(data);

      // Clear previous account cache and stored profile before fetching canonical profile
      queryClient.clear();
      tokenStorage.removeUser();
      tokenStorage.setToken(auth.access_token);

      try {
        const canonicalUser = await getMe();
        return {
          accessToken: auth.access_token,
          user: canonicalUser,
        };
      } catch (err) {
        // Never leave the user authenticated with stale or fabricated profile data
        queryClient.clear();
        logoutAction();
        throw err;
      }
    },

    onSuccess: ({ accessToken, user }) => {
      queryClient.clear();
      loginAction(user, accessToken);

      const redirectParam = searchParams?.get("redirect");
      const target = getSafeRedirectUrl(redirectParam, "/dashboard");
      router.replace(target);
    },
  });
};
