import api from "@/lib/api/axios";
import { API_ENDPOINTS } from "@/lib/api/endpoints";
import { User } from "@/modules/auth/types/auth.types";

export interface Organization {
  id: number;
  name: string;
  slug: string;
  plan: string;
}

export const getCurrentOrganization = async (): Promise<Organization> => {
  const response = await api.get(`${API_ENDPOINTS.ORGANIZATIONS}/current`);
  return response.data;
};

export const createOrganization = async (name: string): Promise<Organization> => {
  const response = await api.post(`${API_ENDPOINTS.ORGANIZATIONS}/`, { name });
  return response.data;
};

export const updateCurrentOrganization = async (name: string): Promise<Organization> => {
  const response = await api.put(`${API_ENDPOINTS.ORGANIZATIONS}/current`, { name });
  return response.data;
};

export const getOrganizationMembers = async (): Promise<User[]> => {
  const response = await api.get(`${API_ENDPOINTS.ORGANIZATIONS}/members`);
  return response.data;
};
