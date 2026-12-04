export type LegalDocId = 'user-agreement' | 'privacy' | 'notice' | 'contact';

export interface LegalTable {
  head: string[];
  rows: string[][];
}

export interface LegalSection {
  id: string;
  title: string;
  paragraphs?: string[];
  bullets?: string[];
  ordered?: string[];
  table?: LegalTable;
  note?: string;
}

export interface LegalDoc {
  id: LegalDocId;
  title: string;
  navTitle: string;
  version: string;
  updatedAt: string;
  effectiveAt: string;
  summary: string;
  sections: LegalSection[];
}
