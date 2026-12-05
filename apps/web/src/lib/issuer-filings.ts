export type FilingFigures = {
  income: { current: number; prior: number };
  profit: { current: number; prior: number };
};

export type FilingSource = {
  title: string;
  publishedOn: string;
  pdf: string;
  page: number;
  figures: FilingFigures;
};

type FilingPeriod = {
  periodEnd: string;
  priorPeriodEnd: string;
};
export type FilingPeerGroup = 'it' | 'banks';

export type IssuerFiling = FilingPeriod & {
  symbol: string;
  company: string;
  incomeLabel: string;
  precision: number;
  peerGroup: FilingPeerGroup | null;
  original: FilingSource;
  corrections: (FilingSource & { reason: string })[];
  version: string;
};

export type FilingSnapshot = FilingPeriod & {
  version: string;
  source: FilingSource;
  incomeGrowth: number | null;
  profitGrowth: number | null;
};

export type FilingAnswer = {
  question: string;
  answer: string;
  evidence: FilingSnapshot;
  disclaimer: string;
};

export type FilingComparison = {
  group: FilingPeerGroup;
  label: string;
  status: 'comparable' | 'unavailable';
  incomeLabel: string | null;
  items: { symbol: string; company: string; precision: number; evidence: FilingSnapshot }[];
  latestPeriods: { symbol: string; periodEnd: string }[];
  disclaimer: string;
};

export type FilingThesis = {
  id: string;
  symbol: string;
  label: string;
  incomeLabel: string;
  precision: number;
  threshold: number | null;
  baseline: FilingSnapshot;
  current: FilingSnapshot | null;
  status:
    | 'waiting_for_update'
    | 'review'
    | 'updated_no_match'
    | 'insufficient_data'
    | 'unavailable';
};

const dates = new Intl.DateTimeFormat('en-IN', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
});

export function filingDate(date: string) {
  return dates.format(new Date(date));
}

export function filingURL(source: FilingSource) {
  return `${source.pdf}#page=${source.page}`;
}

export function filingRupees(precision: number) {
  return new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: precision,
    maximumFractionDigits: precision,
  });
}
