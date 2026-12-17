import api from "@/lib/api/axios";

export interface PlanDetails {
  name: string;
  price_usd: number;
  max_agents: number;
  max_minutes: number;
}

export interface SubscriptionRecord {
  id: number;
  organization_id: number;
  provider: string;
  provider_subscription_id: string | null;
  plan: string;
  status: string;
  current_period_start: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  created_at: string;
  updated_at: string;
}

export interface CurrentSubscriptionResponse {
  plan: string;
  plan_details: PlanDetails;
  agents_used: number;
  minutes_used: number;
  is_expired: boolean;
  subscription: SubscriptionRecord | null;
}

export const getCurrentSubscription = async (): Promise<CurrentSubscriptionResponse> => {
  const response = await api.get("/subscriptions/current");
  return response.data;
};

export const getSubscriptionHistory = async (): Promise<SubscriptionRecord[]> => {
  const response = await api.get("/subscriptions/history");
  return response.data;
};

export const createSubscription = async (
  plan: "starter" | "growth" | "scale"
): Promise<{
  subscription_id: number;
  razorpay_subscription_id: string | null;
  plan: string;
  status: string;
}> => {
  const response = await api.post("/subscriptions/create", null, {
    params: { plan },
  });
  return response.data;
};

export const cancelSubscription = async (
  cancel_at_period_end = true
): Promise<SubscriptionRecord> => {
  const response = await api.post("/subscriptions/cancel", { cancel_at_period_end });
  return response.data;
};
