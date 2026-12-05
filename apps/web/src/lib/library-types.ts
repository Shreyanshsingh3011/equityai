export type SourceDocument = {
  id: string;
  symbol: string;
  title: string;
  kind: string;
  source_url: string;
  published_on: string;
  period_end: string | null;
  created_at: string;
  excerpts: { page: number; text: string }[];
  content_hash: string;
  notice: string;
};
export type DocumentSearch = {
  items: {
    document_id: string;
    title: string;
    page: number;
    text: string;
    source_url: string;
    published_on: string;
    period_end: string | null;
    content_hash: string;
  }[];
  total_matches: number;
  notice: string;
};
export type SavedAnswer = {
  id: string;
  symbol: string;
  question: string;
  generated_at: string;
  as_of: string;
  dataset_version: string;
  view: string;
};
type Observation = {
  id: string;
  name: string;
  value: number | null;
  unit: string;
  validity_status: string;
  reason: string | null;
  period_end: string | null;
  as_of: string | null;
  formula: string;
  source_refs: string[];
  source_snapshot_id: string | null;
};
type Snapshot = {
  id: string;
  symbol: string;
  as_of: string;
  generated_at: string;
  dataset_version: string;
  data_status: string;
  view: string;
  score: number | null;
  evidence_hash: string;
};
export type ResearchChanges = {
  before: Snapshot;
  after: Snapshot;
  changed_observations: number;
  source_version_changed: boolean;
  observations: {
    id: string;
    name: string;
    before: Observation | null;
    after: Observation | null;
    changed: boolean;
    comparable: boolean;
    delta: number | null;
    period_changed: boolean;
  }[];
  parameter_changes: { parameter: string; before: unknown; after: unknown }[];
  notice: string;
  disclaimer: string;
};
