import type { Stock, Score } from './types';
export type ResearchNote = {
  id: string;
  symbol: string;
  title: string;
  thesis: string;
  risks: string;
  status: 'exploring' | 'reviewing' | 'archived';
  review_on: string | null;
  revision: number;
  created_at: string;
  updated_at: string;
  user_authored: true;
  evidence: null | {
    id: string;
    conversation_id: string;
    evidence_hash: string;
    dataset_version: string;
    as_of: string;
    data_status: string;
    question: string;
  };
};
export type Workspace = {
  counts: {
    watchlist: number;
    alerts: number;
    screens: number;
    notes: number;
    saved_answers: number;
  };
  notes: ResearchNote[];
  conversations: {
    conversation_id: string;
    symbol: string;
    last_question: string;
    updated_at: string;
    turn_count: number;
  }[];
};
export type Comparison = {
  items: (Stock & { analysis: Score })[];
  model: 'long_term' | 'swing';
  as_of: string;
  dataset_version: string;
  data_status: string;
  cross_sector: boolean;
  disclaimer: string;
  limitations: string[];
};
