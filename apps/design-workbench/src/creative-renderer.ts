import { creativeFormats, fitImage, wrapCanvasText, type CreativeDraft } from './creative-model';

const productPaths: Record<string, string> = {
  'trail-pack': '<path d="M23 16v-3c0-7 18-7 18 0v3M19 17h26l5 13v25H14V30Z"/><path d="M22 34h20v14H22ZM15 28h34M25 21v7m14-7v7"/>',
  'camp-table': '<path d="m9 24 25-11 22 12-25 12ZM9 24v6l22 12 25-12v-5M17 34v18m30-17v18M25 39l18 14m-7-16L19 52"/>',
  'camp-lamp': '<path d="M22 19c0-15 20-15 20 0M18 22h28l-4 30H22ZM16 53h32M20 20h24M25 28v16m7-16v16m7-16v16"/>',
  'storage-bag': '<path d="M12 20h33l7 29H19ZM12 20l7 29m-2-22h28M8 31h6m8 24h29M17 16h23"/>',
};

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => { const image = new Image(); image.onload = () => resolve(image); image.onerror = () => reject(new Error('图片读取失败，请重新选择有效图片。')); image.src = url; });
}

export async function readLocalImage(file: File) {
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) throw new Error('请选择PNG、JPEG或WebP图片。');
  if (file.size > 8 * 1024 * 1024) throw new Error('图片超过8MB，请缩小后重新选择。');
  const dataUrl = await new Promise<string>((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = () => reject(new Error('本机图片未读完，请重新选择。')); reader.readAsDataURL(file); });
  const image = await loadImage(dataUrl);
  if (image.naturalWidth > 6000 || image.naturalHeight > 6000 || image.naturalWidth * image.naturalHeight > 20_000_000) throw new Error('图片尺寸过大，请缩至6000像素以内且不超过2000万像素。');
  return { dataUrl, name: file.name, width: image.naturalWidth, height: image.naturalHeight };
}

export async function renderCreative(draft: CreativeDraft) {
  await document.fonts.ready;
  const { width, height } = creativeFormats[draft.format];
  const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height;
  const context = canvas.getContext('2d'); if (!context) throw new Error('当前浏览器未提供画布，请换用支持Canvas的浏览器。');
  context.fillStyle = draft.background; context.fillRect(0, 0, width, height);
  context.fillStyle = draft.accent; context.fillRect(0, 0, 14, height);
  const margin = width * 0.06, brandSize = Math.round(width * 0.023), titleSize = Math.round(Math.min(width * 0.052, height * 0.055));
  context.textBaseline = 'top'; context.fillStyle = draft.textColor;
  context.font = `500 ${brandSize}px "Noto Sans", "Noto Sans CJK SC", sans-serif`;
  context.fillText(draft.brand, margin, margin);
  const warnings: string[] = [];
  if (context.measureText(draft.brand).width > width - margin * 2) warnings.push('品牌名称过长，请缩短后导出。');
  const top = margin + brandSize + 28;
  const textHeight = height * 0.31;
  const imageBox = draft.layout === 'center'
    ? { x: margin, y: top, width: width - margin * 2, height: height - margin - textHeight - top - 28 }
    : { x: width * 0.53, y: top, width: width * 0.41, height: height - top - margin };
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="640" height="640"><g fill="none" stroke="#426454" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">${productPaths[draft.productId] || productPaths['trail-pack']}</g></svg>`;
  const image = await loadImage(draft.image?.dataUrl || 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg));
  const fitted = fitImage(image.naturalWidth, image.naturalHeight, imageBox, draft.scale);
  if (!fitted) throw new Error('图片或画布尺寸无效，当前输入已保留。');
  context.drawImage(image, fitted.x, fitted.y, fitted.width, fitted.height);
  const textBox = draft.layout === 'center'
    ? { x: margin, y: height - margin - textHeight, width: width - margin * 2, height: textHeight }
    : { x: margin, y: top + 16, width: width * 0.42, height: height - top - margin - 16 };
  context.font = `600 ${titleSize}px "Noto Sans", "Noto Sans CJK SC", sans-serif`;
  const titleLines = wrapCanvasText(draft.headline, textBox.width, value => context.measureText(value).width);
  const maxTitleLines = draft.format === 'landscape' && draft.layout === 'center' ? 2 : draft.layout === 'split' ? 4 : 3;
  if (titleLines.length > maxTitleLines) warnings.push(`标题超出${maxTitleLines}行，请缩短文字或调整构图。`);
  let y = textBox.y;
  context.fillStyle = draft.textColor;
  for (const line of titleLines.slice(0, maxTitleLines)) { context.fillText(line, textBox.x, y); y += titleSize * 1.2; }
  y += 18;
  const bodySize = Math.round(titleSize * 0.46);
  context.font = `400 ${bodySize}px "Noto Sans", "Noto Sans CJK SC", sans-serif`;
  const bodyLines = draft.subline.trim() ? wrapCanvasText(draft.subline, textBox.width, value => context.measureText(value).width) : [];
  if (bodyLines.length > 4) warnings.push('说明超出4行，请缩短内容。');
  for (const line of bodyLines.slice(0, 4)) { context.fillText(line, textBox.x, y); y += bodySize * 1.5; }
  const buttonSize = Math.round(Math.max(18, titleSize * 0.43));
  const buttonHeight = buttonSize + 28;
  const buttonY = height - margin - buttonHeight;
  if ((draft.cta.trim() && y + 20 > buttonY) || y > height - margin) warnings.push('文字与底部区域重叠，请减少文字或使用竖版。');
  if (draft.cta.trim()) {
    context.font = `500 ${buttonSize}px "Noto Sans", "Noto Sans CJK SC", sans-serif`;
    if (context.measureText(draft.cta).width + 44 > textBox.width) warnings.push('按钮文案超出可用宽度，请缩短后导出。');
    const buttonWidth = Math.min(textBox.width, context.measureText(draft.cta).width + 44);
    context.fillStyle = draft.accent; context.fillRect(textBox.x, buttonY, buttonWidth, buttonHeight);
    context.fillStyle = '#FFFFFF'; context.fillText(draft.cta, textBox.x + 22, buttonY + 14);
  }
  const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(value => value ? resolve(value) : reject(new Error('画布未能生成PNG，请保留输入后重试。')), 'image/png'));
  return { blob, width, height, warnings, imageBox, fitted };
}

export async function blobBase64(blob: Blob) {
  const value = await new Promise<string>((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.onerror = () => reject(new Error('PNG编码未完成，请重试。')); reader.readAsDataURL(blob); });
  return value.slice(value.indexOf(',') + 1);
}
