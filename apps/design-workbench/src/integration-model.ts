import { parseCsv } from './data-preparation.ts';
import { csvMapping, initialFields, type CsvImportDraft } from './local-datasets.ts';
import type { DataRecord, Field, Quality, RuleControl } from './local-api.ts';

export const memberExample = [
  '用户ID,城市,会员等级,累计消费,币种',
  'U001, 杭州 ,黄金会员,358.00,cny',
  'U002,上海,普通会员,120.00,CNY',
  'U002,上海,普通会员,120.00,CNY',
  'U003,,白银会员,255.00,cny',
  'U004,苏州,普通会员,88.00,CNY',
  'U005,北京,白银会员,199.00,CNY',
].join('\n');

export const operations: Record<string, string> = {
  '': '保留原值', trim: '去掉首尾空格', uppercase: '统一为大写', casefold: '统一为小写',
  parse_decimal: '转为数值', parse_timestamp: '统一日期时间',
};

export function recommendedRules(fields: Field[]) {
  const controls: Record<string, RuleControl> = {};
  for (const field of fields) {
    const label = field.label.toLowerCase();
    const operation = /^(币种|currency|currency_code)$/.test(label) ? 'uppercase'
      : /^(累计消费|累计消费金额|金额|total_spent|amount)$/.test(label) ? 'parse_decimal' : 'trim';
    const fill = /^(城市|地区|省份|city|region|province)$/.test(label) ? '未填写' : '';
    controls[field.id] = field.type === 'identifier' ? {operation: '', fill: ''} : {operation, fill};
  }
  return controls;
}

const quote = (value: string) => /[",\r\n]/.test(value) ? '"' + value.replaceAll('"','""') + '"' : value;
export function prepareFiles(inputs: {name: string; text: string}[]) {
  const files = inputs.map(({ name, text }) => {
    const parsed = parseCsv(text);
    if (!parsed.document) throw new Error(name + '：' + parsed.error);
    if (!parsed.document.records.length) throw new Error(name + ' 只有表头，请添加至少一行用户记录。');
    return parsed.document;
  });
  if (!files.length) throw new Error('请选择 CSV 文件。');
  const headers = files[0].headers;
  if (headers.some(h => h.length > 100)) throw new Error('列名请控制在 100 个字符以内。');
  if (files.some(f => f.headers.length !== headers.length || headers.some(h => !f.headers.includes(h))))
    throw new Error('文件的列名不一致。请对照模板统一列名，或分批导入。');
  // Align columns by name before combining channels. Never parse identifiers as numbers.
  const rows = files.flatMap(f => f.records.map(r => headers.map(h => r.cells[f.headers.indexOf(h)])));
  const text = [headers, ...rows].map(r => r.map(quote).join(',')).join('\n');
  if (rows.length > 500 || new TextEncoder().encode(text).length > 1024 * 1024)
    throw new Error('合并后超过 500 条或 1 MB，请分批导入。');
  const { identity, identifierFields } = initialFields('consumer', headers);
  const preferred = headers.find(h => /^(用户|会员|客户|消费者)(id|编号|编码|标识)$|^(user_id|member_id|customer_id|consumer_id|uid|id)$/i.test(h));
  return { headers, rows, text, parts: inputs.map((file,index)=>({name:file.name, count:files[index].records.length})), identity: identity.length ? identity : preferred ? [preferred] : [],
    identifiers: [...new Set([...identifierFields, ...(preferred ? [preferred] : [])])],
    name: (inputs.length === 1 ? inputs[0].name : '多渠道会员合并-' + inputs.length + '份.csv').slice(0, 96) };
}
export type Prepared = ReturnType<typeof prepareFiles>;

export function csvSource(file: Prepared, keys: string[]) {
  const draft: CsvImportDraft = { kind: 'consumer', name: file.name, text: file.text, identity: keys,
    identifierFields: [...new Set([...file.identifiers, ...keys])] };
  const mapping = csvMapping(draft);
  return { draft, fields: mapping.fields.map(f => f.target), identity: mapping.identity_fields };
}

type Row = Quality['rows'][number];
export function changesFor(row: Row, fields: Field[]) {
  const cells = new Map(row.before.map(item => [item.field_id, item.cell]));
  return row.after.flatMap(({field_id, cell}) => {
    const old = cells.get(field_id);
    if (!old || old.value === cell.value && old.type === cell.type && old.state === cell.state) return [];
    const label = fields.find(f => f.id === field_id)?.label ?? field_id;
    const fill = old.state === 'unknown' && cell.state === 'known' || cell.derivation === 'imputed';
    const typeChange = old.value === cell.value && old.type !== cell.type;
    const before = old.value === null ? '空值' : '“' + String(old.value).replace(/^ +| +$/g,s=>'␣'.repeat(s.length)) + '”';
    return [{ label, fill, text: typeChange ? label + '转为' + (cell.type === 'decimal' ? '数值' : '日期时间')
      : label + ' ' + before + ' → ' + (cell.value === null ? '空值' : '“' + cell.value + '”') }];
  });
}
export function summarize(quality: Quality, fields: Field[]) {
  const entries = quality.rows.map((row, index) => ({row, index, changes: changesFor(row, fields)}));
  const accepted = entries.filter(e => e.row.disposition === 'retained');
  const changes = accepted.flatMap(e => e.changes);
  return { entries, accepted, filled: changes.filter(c => c.fill).length, formatted: changes.filter(c => !c.fill).length };
}

export function valueOf(cells: DataRecord['cells'], id: string) {
  return cells.find(cell => cell.field_id === id)?.cell.value ?? '';
}
export function cleanedCsv(fields: Field[], rows: DataRecord['cells'][]) {
  const literal = (v: string) => quote(/^[\s]*[=+@\-]|^[\t\r\n]/.test(v) ? "'" + v : v);
  return '\uFEFF' + [fields.map(f => f.label), ...rows.map(r => fields.map(f => valueOf(r, f.id)))]
    .map(row => row.map(literal).join(',')).join('\r\n');
}

export function issueAdvice(reasons: string[]) {
  return reasons.map(reason=>{
    if (reason.includes('同一去重键')) return '同一用户的资料不一致，请核对后只保留正确的一条。';
    if (reason.includes('去重身份不完整')) return '缺少用户标识，请补全用户 ID。';
    return reason;
  }).join(' ') || '请检查原始值和清洗规则。';
}

export type FilePart = {name:string;count:number};
export function locateRecord(index:number, files:FilePart[]) {
  if (files.length > 1) {
    let offset = index;
    for (const file of files) {
      if (offset < file.count) return file.name + ' · 第 ' + (offset+1) + ' 条';
      offset -= file.count;
    }
  }
  return '第 ' + (index+1) + ' 条';
}
