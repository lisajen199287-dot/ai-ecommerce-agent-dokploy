export type CsvRecord = { number: number; startLine: number; endLine: number; cells: string[] };
export type CsvDocument = { headers: string[]; rawHeaders: string[]; records: CsvRecord[]; ignoredBlank: number };
export type CsvParse = { document: CsvDocument | null; error: string | null };
export const previewLimits = { bytes: 1024 * 1024, records: 500, columns: 40 };

export function parseCsv(text: string, delimiter = ',', limits = previewLimits): CsvParse {
  if (![',', ';', '\t'].includes(delimiter)) return { document: null, error: '请选择逗号、分号或制表符。' };
  if (new TextEncoder().encode(text).byteLength > limits.bytes) return { document: null, error: `当前预览最多处理${limits.bytes/1024/1024}MB文件，请缩小范围。` };
  if (text.includes('\0')) return { document: null, error: '文件包含空字节，请使用UTF-8文本CSV。' };
  const input = text.startsWith('\uFEFF') ? text.slice(1) : text;
  const records: CsvRecord[] = [];
  let cells: string[] = [], field = '', state: 'plain' | 'quoted' | 'closed' = 'plain';
  let line = 1, startLine = 1, ignoredBlank = 0;
  const finishRecord = () => {
    cells.push(field); field = ''; state = 'plain';
    if (cells.every(value => !value.trim())) ignoredBlank++;
    else records.push({ number: records.length + 1, startLine, endLine: line, cells });
    cells = [];
  };
  for (let index = 0; index < input.length; index++) {
    const char = input[index];
    if (state === 'quoted') {
      if (char === '"') {
        if (input[index + 1] === '"') { field += '"'; index++; }
        else state = 'closed';
      } else {
        field += char;
        if (char === '\n' || char === '\r' && input[index + 1] !== '\n') line++;
      }
      continue;
    }
    if (char === delimiter) { cells.push(field); field = ''; state = 'plain'; }
    else if (char === '\r' || char === '\n') {
      finishRecord(); if (char === '\r' && input[index + 1] === '\n') index++;
      line++; startLine = line;
    } else if (state === 'closed') return { document: null, error: `第${line}行闭合引号后仍有字符，请检查分隔符或引号。` };
    else if (char === '"') {
      if (field) return { document: null, error: `第${line}行的引号出现在字段中间，请使用成对引号并转义。` };
      state = 'quoted';
    } else field += char;
    if (cells.length >= limits.columns) return { document: null, error: '当前预览最多40列，请缩小字段范围。' };
    if (records.length > limits.records + 1) return { document: null, error: `当前预览最多${limits.records}条数据，请缩小范围。` };
  }
  if (state === 'quoted') return { document: null, error: `从第${startLine}行开始的引号未闭合，原来源已保留。` };
  if (field || cells.length || state === 'closed') finishRecord();
  if (!records.length) return { document: null, error: '文件没有有效表头，请检查CSV内容。' };
  const rawHeaders = records.shift()!.cells, headers = rawHeaders.map(value => value.trim());
  if (headers.length > limits.columns || headers.some(value => !value)) return { document: null, error: '表头不能留空，且最多40列。' };
  if (new Set(headers).size !== headers.length) return { document: null, error: '表头规范空格后有重名，请先区分这些列。' };
  if (records.length > limits.records) return { document: null, error: `当前预览最多${limits.records}条数据。` };
  for (const record of records) if (record.cells.length !== headers.length) return { document: null, error: `第${record.startLine}行有${record.cells.length}列，表头有${headers.length}列。` };
  return { document: { headers, rawHeaders, records: records.map((row, index) => ({ ...row, number: index + 1 })), ignoredBlank }, error: null };
}

export const targetFields = [
  { key: 'accountId', label: '渠道账户标识', required: true, aliases: ['store_id', 'account_id'] },
  { key: 'productId', label: '商品外部ID', required: true, aliases: ['product_id'] },
  { key: 'variantId', label: '规格外部ID', required: true, aliases: ['variant_id', 'variant_ref'] },
  { key: 'title', label: '商品标题', required: true, aliases: ['title', 'product_title'] },
  { key: 'sku', label: 'SKU', required: false, aliases: ['sku', 'variant_sku'] },
  { key: 'price', label: '销售单价', required: true, aliases: ['price', 'unit_price'] },
  { key: 'currency', label: '币种', required: true, aliases: ['currency'] },
  { key: 'tracking', label: '库存追踪方式', required: false, aliases: ['inventory_tracking', 'tracking'] },
  { key: 'quantity', label: '可用数量', required: false, aliases: ['inventory_quantity', 'quantity'] },
  { key: 'status', label: '商品状态', required: false, aliases: ['status'] },
] as const;
export type TargetField = typeof targetFields[number]['key'];
export type Mapping = Record<TargetField, number | null>;
export type NormalizationRules = { trimText: boolean; normalizeNumbers: boolean; uppercaseCurrency: boolean; normalizeStatus: boolean; mergeExact: boolean };
export const defaultRules: NormalizationRules = { trimText: true, normalizeNumbers: true, uppercaseCurrency: true, normalizeStatus: true, mergeExact: true };
export const normalizationRuleVersion = 'demo-product-normalization-20261029-v1';
export const demoCurrencies = ['USD', 'CNY', 'EUR', 'GBP', 'JPY', 'CAD', 'AUD'];
export type DataSource = { id: string; name: string; origin: 'fictional' | 'local_file'; sha256: string; byteLength: number; loadedAt: string; delimiter: ',' | ';' | '\t'; text: string; document: CsvDocument };
export type NormalizedProduct = {
  accountId: string; productId: string; variantId: string; title: string; sku: string | null;
  price: string; currency: string; status: 'active' | 'draft' | 'archived' | 'unknown';
  tracking: 'tracked' | 'untracked' | 'unknown'; quantity: number | null;
  quantityState: 'known' | 'unknown' | 'not_applicable'; quantityReason: string | null;
};
export type QualityRow = { source: CsvRecord; disposition: 'ready' | 'merged' | 'rejected'; normalized: NormalizedProduct | null; changes: { field: TargetField; before: string; after: string; reason: string }[]; issues: string[]; sourceRows: number[] };
export type NormalizationResult = { fingerprint: string; ruleVersion: string; rows: QualityRow[]; output: NormalizedProduct[]; summary: { input: number; retained: number; merged: number; rejected: number; unknownInventory: number } };
export type DataSnapshot = { id: string; version: number; name: string; source: DataSource; mapping: Mapping; rules: NormalizationRules; result: NormalizationResult; outputSha256: string; savedAt: string };
export const preparationFingerprint = (source: DataSource, mapping: Mapping, rules: NormalizationRules) => JSON.stringify({ source: source.sha256, name: source.name, origin: source.origin, delimiter: source.delimiter, mapping, rules, ruleVersion: normalizationRuleVersion });
export function autoMap(headers: string[]): Mapping {
  return Object.fromEntries(targetFields.map(field => { const hits = headers.map((name, index) => (field.aliases as readonly string[]).includes(name.toLowerCase()) ? index : -1).filter(index => index >= 0); return [field.key, hits.length === 1 ? hits[0] : null]; })) as Mapping;
}
export function validateMapping(mapping: Mapping, columnCount: number) {
  const errors: Partial<Record<TargetField, string>> = {};
  for (const field of targetFields) {
    const index = mapping[field.key];
    if (index === null) { if (field.required) errors[field.key] = `为${field.label}选择来源列。`; }
    else if (!Number.isInteger(index) || index < 0 || index >= columnCount) errors[field.key] = '来源列已变化，请重新选择。';
    else if (targetFields.some(other => other.key !== field.key && mapping[other.key] === index)) errors[field.key] = '同一来源列不能同时作为两个不同字段，请核对映射。';
  }
  return errors;
}

export function normalizeProducts(source: DataSource, mapping: Mapping, rules: NormalizationRules): NormalizationResult {
  if (Object.keys(validateMapping(mapping, source.document.headers.length)).length) throw new Error('字段映射不完整或存在冲突。');
  const rows: QualityRow[] = source.document.records.map(record => {
    const raw = Object.fromEntries(targetFields.map(field => [field.key, mapping[field.key] === null ? '' : record.cells[mapping[field.key]!]])) as Record<TargetField, string>;
    const normalized: NormalizedProduct = { accountId: raw.accountId, productId: raw.productId, variantId: raw.variantId, title: raw.title, sku: raw.sku || null, price: raw.price, currency: raw.currency, status: 'unknown', tracking: 'unknown', quantity: null, quantityState: 'unknown', quantityReason: '库存追踪方式尚未确认' };
    const changes: QualityRow['changes'] = [], issues: string[] = [];
    const change = (field: TargetField, before: string, after: string, reason: string) => { if (before !== after) changes.push({ field, before, after, reason }); };
    for (const key of ['accountId', 'productId', 'variantId'] as const) {
      if (!raw[key] || raw[key] !== raw[key].trim() || raw[key].length > (key === 'accountId' ? 256 : 512)) issues.push(`${targetFields.find(field => field.key === key)!.label}为空、含首尾空格或过长；标识未被自动改写。`);
    }
    if (rules.trimText) { normalized.title = raw.title.trim(); normalized.sku = raw.sku.trim() || null; change('title', raw.title, normalized.title, '去除标题首尾空格'); change('sku', raw.sku, normalized.sku || '', '去除SKU首尾空格'); }
    if (!normalized.title.trim() || normalized.title.length > 1000) issues.push('商品标题为空或超过1000字符。');
    if ((normalized.sku?.length || 0) > 200) issues.push('SKU超过200字符，原值已保留。');
    let price = raw.price;
    if (rules.normalizeNumbers) { price = price.trim().replace(/^0+(?=\d)/, ''); change('price', raw.price, price, '规范金额文本，保留小数精度'); }
    if (price.length > 40 || !/^(0|[1-9]\d*)(\.\d{1,6})?$/.test(price)) issues.push('销售单价缺失或格式不符，未将空值补成0。');
    normalized.price = price;
    if (rules.uppercaseCurrency) normalized.currency = raw.currency.trim().toUpperCase();
    change('currency', raw.currency, normalized.currency, '规范币种大小写与空格');
    if (!demoCurrencies.includes(normalized.currency)) issues.push(`本次演示规则不支持币种${normalized.currency || '（空）'}，请保留原值核对。`);
    const tracking = raw.tracking.trim().toLowerCase();
    if (['tracked', 'true', '1'].includes(tracking)) normalized.tracking = 'tracked';
    else if (['untracked', 'false', '0'].includes(tracking)) normalized.tracking = 'untracked';
    change('tracking', raw.tracking, normalized.tracking, '统一追踪方式；缺失保留未知');
    if (normalized.tracking === 'untracked') { normalized.quantityState = 'not_applicable'; normalized.quantityReason = '来源未追踪库存，数量不作为可用库存'; }
    else if (normalized.tracking === 'tracked' && raw.quantity.trim()) {
      const quantity = rules.normalizeNumbers ? raw.quantity.trim().replace(/^(-?)0+(?=\d)/, '$1') : raw.quantity;
      if (!/^-?(0|[1-9]\d*)$/.test(quantity) || !Number.isSafeInteger(Number(quantity))) issues.push('可用数量不是安全范围内的整数，原值已保留。');
      else { normalized.quantity = Number(quantity); normalized.quantityState = 'known'; normalized.quantityReason = null; }
    } else if (normalized.tracking === 'tracked') normalized.quantityReason = '追踪库存但本次未提供数量';
    change('quantity', raw.quantity, normalized.quantityState === 'known' ? String(normalized.quantity) : normalized.quantityState === 'not_applicable' ? '不适用' : '未知', normalized.quantityReason || '规范数量文本');
    const status = rules.normalizeStatus ? raw.status.trim().toLowerCase() : raw.status;
    if (['active', 'draft', 'archived'].includes(status)) normalized.status = status as NormalizedProduct['status'];
    change('status', raw.status, normalized.status, '统一商品状态；未识别值保留未知');
    return { source: record, disposition: issues.length ? 'rejected' : 'ready', normalized, changes, issues, sourceRows: [record.number] };
  });
  const groups = new Map<string, QualityRow[]>();
  for (const row of rows) {
    const item = row.normalized!;
    if (![item.accountId, item.variantId].every(value => value && value === value.trim())) continue;
    const key = JSON.stringify([item.accountId, item.variantId]);
    groups.set(key, [...(groups.get(key) || []), row]);
  }
  for (const group of groups.values()) {
    if (group.length < 2) continue;
    for (const row of group) row.sourceRows = group.map(item => item.source.number);
    const identical = group.every(row => row.disposition === 'ready' && JSON.stringify(row.normalized) === JSON.stringify(group[0].normalized));
    if (identical && rules.mergeExact) {
      group[0].sourceRows = group.map(row => row.source.number);
      for (const row of group.slice(1)) { row.disposition = 'merged'; row.issues.push(`与源记录${group[0].source.number}的标准值相同，合并来源记录。`); }
    } else for (const row of group) { row.disposition = 'rejected'; row.issues.push(identical ? '相同规格存在重复记录；当前未启用完全相同记录合并。' : '同一账户与规格存在冲突或无效来源行，整组保留核对，未擅自选择一个值。'); }
  }
  const output = rows.filter(row => row.disposition === 'ready').map(row => structuredClone(row.normalized!));
  return { fingerprint: preparationFingerprint(source, mapping, rules), ruleVersion: normalizationRuleVersion, rows, output, summary: {
    input: rows.length, retained: output.length, merged: rows.filter(row => row.disposition === 'merged').length, rejected: rows.filter(row => row.disposition === 'rejected').length,
    unknownInventory: output.filter(row => row.quantityState === 'unknown').length,
  } };
}

export type ConnectorDraft = { id: string | null; name: string; kind: 'mysql' | 'api'; host: string; port: string; database: string; tables: string; baseUrl: string; resourcePath: string };
export type SavedConnector = { id: string; draft: ConnectorDraft; savedAt: string; phase: 'configuration_only' };
export const emptyConnector: ConnectorDraft = { id: null, name: '', kind: 'api', host: '', port: '3306', database: '', tables: '', baseUrl: '', resourcePath: '/products' };
export function validateConnector(draft: ConnectorDraft) {
  const errors: Partial<Record<keyof ConnectorDraft, string>> = {};
  if (!draft.name.trim()) errors.name = '填写配置名称。';
  if (draft.kind === 'mysql') {
    if (!/^[a-z0-9.-]+$/i.test(draft.host)) errors.host = '填写主机名或IPv4地址，端口与凭据分别填写。';
    if (!/^\d+$/.test(draft.port) || Number(draft.port) < 1 || Number(draft.port) > 65535) errors.port = '端口需在1至65535之间。';
    if (!draft.database.trim()) errors.database = '填写数据库名称。';
  } else {
    try { const url = new URL(draft.baseUrl); if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) errors.baseUrl = '使用HTTPS基础地址，不包含用户名、密码、查询参数或片段。'; } catch { errors.baseUrl = '填写有效HTTPS基础地址。'; }
    if (!draft.resourcePath.startsWith('/') || draft.resourcePath.startsWith('//') || /[?#]/.test(draft.resourcePath)) errors.resourcePath = '资源路径以单个/开头，不包含查询参数或片段。';
  }
  return errors;
}

export type DataPreparationState = { view: 'channels' | 'connectors' | 'quality'; connectorDraft: ConnectorDraft; connectors: SavedConnector[]; source: DataSource | null; mapping: Mapping | null; rules: NormalizationRules; result: NormalizationResult | null; snapshots: DataSnapshot[]; rowFilter: 'all' | 'ready' | 'merged' | 'rejected'; page: number; sourceError: string };
export const initialDataPreparationState: DataPreparationState = { view: 'channels', connectorDraft: emptyConnector, connectors: [], source: null, mapping: null, rules: defaultRules, result: null, snapshots: [], rowFilter: 'all', page: 0, sourceError: '' };
