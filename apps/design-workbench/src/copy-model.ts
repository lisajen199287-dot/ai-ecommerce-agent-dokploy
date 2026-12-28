export type CopyContext = { productId: string; language: 'en' | 'zh'; style: 'clear' | 'short' | 'detail' };
export type CopyContent = { context: CopyContext; headline: string; body: string };
export type CopyIssue = { field: 'headline' | 'body'; start: number; end: number; word: string; reason: string };
export type CopyReview = { fingerprint: string; dictionaryVersion: string; issues: CopyIssue[] };
export type CopyVersion = { version: number; content: CopyContent; review: CopyReview | null };
export type CopyState = CopyContent & {
  sourceContext: CopyContext; review: CopyReview | null; versions: CopyVersion[];
  lastSavedFingerprint: string | null;
};
export const dictionaryVersion = 'demo-review-words-v1';
export const copyContextKey = (context: CopyContext) => JSON.stringify(context);
export const copyFingerprint = (content: CopyContent) => JSON.stringify({ context: content.context, headline: content.headline, body: content.body });
export const initialCopyState: CopyState = {
  context: { productId: 'trail-pack', language: 'en', style: 'clear' },
  sourceContext: { productId: 'trail-pack', language: 'en', style: 'clear' },
  headline: '', body: '', review: null, versions: [], lastSavedFingerprint: null,
};

// Fictional review terms used only to validate the editor. Not a platform policy or legal rule set.
const demoReviewWords = [
  { pattern: '\\bbest\\b|第一|最强', reason: '演示规则：绝对化比较需要可核验依据。' },
  { pattern: '\\bguaranteed\\b|保证', reason: '演示规则：承诺需要明确适用条件和依据。' },
  { pattern: '\\bwaterproof\\b|防水', reason: '演示商品未提供防水等级报告，需核验事实。' },
];

export function reviewCopy(content: CopyContent): CopyReview {
  const issues: CopyIssue[] = [];
  for (const field of ['headline', 'body'] as const) {
    for (const entry of demoReviewWords) {
      for (const match of content[field].matchAll(new RegExp(entry.pattern, 'giu'))) {
        issues.push({ field, start: match.index, end: match.index + match[0].length, word: match[0], reason: entry.reason });
      }
    }
  }
  issues.sort((a, b) => a.field.localeCompare(b.field) || a.start - b.start);
  return { fingerprint: copyFingerprint(content), dictionaryVersion, issues };
}

export function getDemoCopy(context: CopyContext, name: string): CopyContent {
  const english = context.language === 'en';
  const headlines = english
    ? { clear: `Meet the ${name}`, short: `${name}. Ready for the day.`, detail: `A closer look at the ${name}` }
    : { clear: `认识${name}`, short: `${name}，轻装出发`, detail: `进一步了解${name}` };
  const facts: Record<string, [string, string]> = {
    'trail-pack': ['A 20L day pack with separate compartments. Check the available colors and confirmed specifications before ordering.', '20L日用容量，分隔收纳。选购前请核对颜色及已确认的规格。'],
    'camp-table': ['A folding table with an aluminum-alloy frame. Check the confirmed dimensions and load rating before ordering.', '铝合金框架，可折叠收纳。选购前请核对已确认的尺寸和承重。'],
    'storage-bag': ['A three-piece organizer set for travel essentials. Check the confirmed dimensions before ordering.', '三件套旅行分装收纳。选购前请核对已确认的尺寸。'],
    'camp-lamp': ['A portable camp light. Confirm battery, transport and certification details before ordering.', '便携营地照明。选购前请核验电池、运输及认证资料。'],
  };
  return { context: structuredClone(context), headline: headlines[context.style], body: facts[context.productId][english ? 0 : 1] };
}
