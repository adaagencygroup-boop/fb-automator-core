export type Module7ActionType = "POST" | "COMMENT";

export type GroupCampaignStatus =
  | "SCHEDULED"
  | "QUEUED"
  | "RUNNING"
  | "PAUSED"
  | "STOPPING"
  | "COMPLETED"
  | "PARTIAL"
  | "STOPPED"
  | "CANCELLED"
  | "FAILED"
  | string;

export interface GroupAccount {
  id?: string | number;
  uid?: string;
  name?: string;
  profile_name?: string;
  email?: string;
  mail?: string;
  status?: string;
  [key: string]: unknown;
}

export interface GroupApiCredential {
  id: string;
  model?: string;
  configured?: boolean;
  [key: string]: unknown;
}

export interface GroupSettings {
  credentials?: GroupApiCredential[];
  credential_id?: string;
  threads?: number | string;
  headless?: boolean;
  rest_minutes?: number | string;
  max_posts?: number | string;
  [key: string]: unknown;
}

export interface GroupAiGenerationVariables {
  data: Record<string, unknown>;
  signal?: AbortSignal;
}

export interface GroupMediaUploadVariables {
  formData: FormData;
  campaignId?: string | number | null;
}

export interface GroupMediaUploadResponse {
  files?: Array<{ path?: string; relative_path?: string; saved_name?: string }>;
  [key: string]: unknown;
}

export interface GroupAiGenerationResponse {
  posts?: string[];
  comments?: string[];
  [key: string]: unknown;
}

export interface GroupCampaignToggleVariables {
  jobId: string | number;
  resume: boolean;
}

export interface GroupCampaign {
  id: string | number;
  name?: string;
  description?: string;
  action_type?: Module7ActionType;
  status?: GroupCampaignStatus;
  total_interactions?: number;
  [key: string]: unknown;
}

export interface GroupCampaignResult {
  id?: string | number;
  stt?: number | string;
  status?: string;
  account_name?: string;
  account_uid?: string;
  group_name?: string;
  created_at?: string;
  result_message?: string;
  result_url?: string;
  group_url?: string;
  has_permalink?: boolean;
  action_type?: string;
  [key: string]: unknown;
}

export interface GroupHistoryRecord extends GroupCampaignResult {
  time?: string;
  campaign_name?: string;
  group_uid?: string;
  content?: string;
  result?: string;
}

export interface GroupHistoryStats {
  total?: number;
  success?: number;
  failed?: number;
  success_rate?: string;
  failed_rate?: string;
}

export interface GroupCampaignJob extends ActiveGroupCampaign {
  name?: string;
  campaign_name?: string;
  message?: string;
  success?: number;
  total?: number;
}

export interface ActiveGroupCampaign {
  job_id: string | number;
  campaign_id?: string | number;
  action_type?: Module7ActionType;
  status?: GroupCampaignStatus;
  [key: string]: unknown;
}

export interface GroupCampaignFilters {
  q?: string;
  time_filter?: string;
  from_date?: string;
  to_date?: string;
  action_type?: string;
  status?: string;
}

export interface GroupHistoryFilters {
  q?: string;
  campaign_id?: string;
  action_type?: string;
  status?: string;
  from_date?: string;
  to_date?: string;
  page?: number;
  page_size?: number;
  include_campaigns?: boolean;
}

export interface GroupCampaignListResponse {
  campaigns?: GroupCampaign[];
  total?: number;
  [key: string]: unknown;
}

export interface ActiveGroupCampaignsResponse {
  items?: ActiveGroupCampaign[];
}

export interface GroupCampaignDetailsResponse {
  campaign?: GroupCampaign;
  details?: GroupCampaignResult[];
  [key: string]: unknown;
}

export interface GroupHistoryResponse {
  records?: GroupHistoryRecord[];
  campaigns?: Array<Record<string, unknown>>;
  stats?: GroupHistoryStats;
  pagination?: { total_pages?: number; [key: string]: unknown };
  [key: string]: unknown;
}
