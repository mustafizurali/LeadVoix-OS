import api from "@/lib/api/axios";
import { API_ENDPOINTS } from "@/lib/api/endpoints";
import {
  LoginRequest,
  LoginResponse,
  SignupRequest,
  SignupResponse,
  User,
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

export const getMe = async (): Promise<User> => {
  const response = await api.get(API_ENDPOINTS.AUTH.ME);
  return response.data;
};

export const updateMe = async (name: string): Promise<User> => {
  const response = await api.put(API_ENDPOINTS.AUTH.ME, { name });
  return response.data;
};

export const changePassword = async (
  current_password: string,
  new_password: string
): Promise<{ message: string }> => {
  const response = await api.post(API_ENDPOINTS.AUTH.CHANGE_PASSWORD, {
    current_password,
    new_password,
  });
  return response.data;
};