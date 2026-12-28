export const creativeFormats = {
  square: { label: '正方形', width: 1080, height: 1080 },
  portrait: { label: '竖版', width: 1080, height: 1350 },
  landscape: { label: '横版', width: 1200, height: 628 },
};
export type CreativeFormat = keyof typeof creativeFormats;
export type CreativeLayout = 'center' | 'split';
export type CreativeTemplate = { id: string; name: string; layout: CreativeLayout; background: string; textColor: string; accent: string };
export type CreativeImage = { dataUrl: string; name: string; width: number; height: number; productId: string };
export type CreativeCopy = { productId: string; headline: string; body: string; version: number | null; review: string };
export type CreativeDraft = {
  name: string; productId: string; templateId: string; layout: CreativeLayout;
  format: CreativeFormat; brand: string; headline: string; subline: string; cta: string;
  background: string; textColor: string; accent: string; scale: number;
  image: CreativeImage | null; copySource: string;
};
export type CreativeVersion = { version: number; draft: CreativeDraft; fingerprint: string };
export type CreativeState = { draft: CreativeDraft; templates: CreativeTemplate[]; versions: CreativeVersion[]; pendingCopy: CreativeCopy | null };
export const initialCreativeState: CreativeState = {
  draft: { name: '徒步包创意样稿', productId: 'trail-pack', templateId: 'TEMPLATE-FOCUS', layout: 'center',
    format: 'square', brand: 'Demo store', headline: 'Pack for a day outside', subline: 'A 20L day pack with separate compartments.', cta: 'Explore details',
    background: '#E9EFEB', textColor: '#1D3034', accent: '#163F46', scale: 1, image: null, copySource: '人工编写的演示文案' },
  templates: [
    { id: 'TEMPLATE-FOCUS', name: '主体与说明', layout: 'center', background: '#E9EFEB', textColor: '#1D3034', accent: '#163F46' },
    { id: 'TEMPLATE-SPLIT', name: '图文并列', layout: 'split', background: '#F1F0E8', textColor: '#253B35', accent: '#3E6450' },
  ], versions: [], pendingCopy: null,
};

export const creativeFingerprint = (draft: CreativeDraft) => JSON.stringify(draft);
export type Box = { x: number; y: number; width: number; height: number };
export function fitImage(width: number, height: number, box: Box, scale = 1): Box | null {
  if (![width, height, box.width, box.height, scale].every(Number.isFinite) || width <= 0 || height <= 0 || box.width <= 0 || box.height <= 0 || scale <= 0 || scale > 1) return null;
  const ratio = Math.min(box.width / width, box.height / height) * scale;
  return { x: box.x + (box.width - width * ratio) / 2, y: box.y + (box.height - height * ratio) / 2, width: width * ratio, height: height * ratio };
}

export function validateCreative(draft: CreativeDraft) {
  const errors: Record<string, string> = {};
  if (!draft.name.trim()) errors.name = '填写画布名称，便于保存和查找。';
  if (!draft.headline.trim()) errors.headline = '填写标题后再生成预览。';
  if (draft.headline.length > 80) errors.headline = '标题最多80字符，请缩短后再预览。';
  if (draft.subline.length > 180) errors.subline = '说明最多180字符。';
  if (draft.cta.length > 24) errors.cta = '按钮文案最多24字符。';
  for (const key of ['background', 'textColor', 'accent'] as const) if (!/^#[a-f0-9]{6}$/i.test(draft[key])) errors[key] = '使用六位十六进制颜色，例如#163F46。';
  if (!Number.isFinite(draft.scale) || draft.scale < 0.6 || draft.scale > 1) errors.scale = '主体占比需在60%至100%之间。';
  if (draft.image && draft.image.productId !== draft.productId) errors.image = '图片来自之前的商品，请确认关联或重新选图。';
  return errors;
}

export function parseCreativeTemplate(raw: string): { template: Omit<CreativeTemplate, 'id'> | null; error: string | null } {
  let value;
  try { value = JSON.parse(raw); } catch { return { template: null, error: '模板不是有效JSON，请检查文件。' }; }
  if (!value || value.kind !== 'aiec_design_template' || value.schema_version !== 1 || typeof value.name !== 'string' || !value.name.trim() || value.name.length > 50
    || !['center', 'split'].includes(value.layout) || ['background', 'textColor', 'accent'].some(key => typeof value[key] !== 'string' || !/^#[a-f0-9]{6}$/i.test(value[key]))) {
    return { template: null, error: '模板需包含名称、center/split布局和三个六位颜色；格式版本为1。' };
  }
  return { template: { name: value.name.trim(), layout: value.layout, background: value.background, textColor: value.textColor, accent: value.accent }, error: null };
}

export function wrapCanvasText(text: string, maxWidth: number, measure: (value: string) => number): string[] {
  if (maxWidth <= 0) return [];
  const lines: string[] = [];
  for (const paragraph of text.split('\n')) {
    let line = '';
    for (const token of paragraph.match(/\S+|\s+/gu) || []) {
      if (measure(line + token) <= maxWidth) { line += token; continue; }
      if (line.trim()) { lines.push(line.trimEnd()); line = ''; }
      const clean = token.trimStart();
      for (const char of Array.from(clean)) {
        if (line && measure(line + char) > maxWidth) { lines.push(line.trimEnd()); line = ''; }
        line += char;
      }
    }
    lines.push(line.trimEnd());
  }
  return lines;
}
