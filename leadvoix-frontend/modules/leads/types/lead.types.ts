export interface Lead {
  id: number;

  first_name: string;
  last_name: string | null;

  email: string | null;
  phone: string | null;

  company: string | null;

  source: string | null;

  notes: string | null;

  status: string;

  organization_id: number;

  created_at: string;
  updated_at: string;
}

export interface CreateLeadPayload {
  first_name: string;

  last_name?: string;

  email?: string;

  phone?: string;

  company?: string;

  source?: string;

  notes?: string;
}

export interface UpdateLeadPayload {
  first_name?: string;

  last_name?: string;

  email?: string;

  phone?: string;

  company?: string;

  source?: string;

  notes?: string;

  status?: string;
}

export interface LeadListResponse {
  items: Lead[];

  total: number;

  page: number;

  limit: number;

  total_pages: number;
}

export interface LeadConvertDealPayload {
  title?: string;
  amount?: string | number;
  currency?: string;
  pipeline_id: number;
  stage_id: number;
  expected_close_date?: string;
  description?: string;
}

export interface LeadConvertPayload {
  contact_id?: number;
  create_new_contact_if_exists?: boolean;
  company_id?: number;
  company_name?: string;
  create_company_if_missing?: boolean;
  deal_data?: LeadConvertDealPayload;
}

export interface LeadConvertResponse {
  success: boolean;
  lead: Lead;
  contact: { id: number; first_name: string; last_name: string | null; email: string | null };
  company: { id: number; name: string } | null;
  deal: { id: number; title: string; status: string } | null;
  activity_id: number;
}