import api from "@/lib/api/axios";
import { API_ENDPOINTS } from "@/lib/api/endpoints";
import {
  LoginRequest,
  LoginResponse,
  SignupRequest,
  SignupResponse,
} from "../types/auth.types";

export const login = async (
  data: LoginRequest
): Promise<LoginResponse> => {
  const response = await api.post(API_ENDPOINTS.AUTH.LOGIN, data);

  return response.data;
};

export const register = async (
  data: SignupRequest
): Promise<SignupResponse> => {
  const response = await api.post(
    API_ENDPOINTS.AUTH.REGISTER,
    data
  );

  return response.data;
};

export const forgotPassword = async (
  email: string
): Promise<{ message: string }> => {
  const response = await api.post(API_ENDPOINTS.AUTH.FORGOT_PASSWORD, { email });
  return response.data;
};

export const resetPassword = async (
  token: string,
  new_password: string
): Promise<{ message: string }> => {
  const response = await api.post(API_ENDPOINTS.AUTH.RESET_PASSWORD, {
    token,
    new_password,
  });
  return response.data;
};