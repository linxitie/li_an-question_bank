import type { LegalDoc, LegalDocId } from './types';
import { userAgreement } from './userAgreement';
import { privacy } from './privacy';
import { legalNotice } from './notice';
import { contact } from './contact';

export const LEGAL_DOCS: LegalDoc[] = [userAgreement, privacy, legalNotice, contact];

export const LEGAL_DOC_MAP: Record<LegalDocId, LegalDoc> = {
  'user-agreement': userAgreement,
  privacy,
  notice: legalNotice,
  contact
};

export function getLegalDoc(id: string): LegalDoc | undefined {
  return LEGAL_DOCS.find((doc) => doc.id === id);
}
