import type { ShopifyState, Version } from './local-api';

export type ApiField = { source_field: string; target: { id: string; label: string; type: 'text' | 'identifier'; required: boolean } };
export type ApiSource = ShopifyState & { id: string; dataset_kind: string; fields: ApiField[]; identity_fields: string[]; origin?: string; resource_key?: string };

export function connectionResourceKey(source: ApiSource): string { return source.resource_key || 'records'; }
export function connectionReadScope(source: ApiSource): string {
  return source.profile?.connector === 'csv' ? 'read_uploaded_records' : 'read_records';
}
export function connectionSourceLabel(source: ApiSource): string {
  const value = source.profile?.source as Record<string, unknown> | undefined;
  if (value?.kind === 'mysql') return 'MySQL · ' + String(value.host) + ':' + String(value.port) + '/' + String(value.database) + ' · ' + String((value.tables as string[]).join('、'));
  if (value?.kind === 'csv') return '固定CSV文件 · ' + String((value.file as { byte_length: number }).byte_length) + ' 字节 · UTF-8 / 逗号 / 有表头';
  return String(value?.base_url || '') + String(value?.resource_path || '');
}
export type ApiDraft = { connection_id: string; name: string; fields: ApiField[]; identity_fields: string[]; expected_version: Version | null };
export type ApiDraftError = { field: string; message: string };

export function apiDraftKey(workspace: string, source: string): string { return `aiec-api-source-v1:${workspace}:${source}`; }
export function apiDraft(source: ApiSource, identifier: string): ApiDraft {
  return { connection_id: source.connection?.id || identifier, name: String(source.profile?.name || ''),
    fields: structuredClone(source.fields), identity_fields: [...source.identity_fields],
    expected_version: source.profile?.expected_version as Version | null };
}
export function sameApiVersion(a: Version | null, b: Version | null): boolean {
  return a === null && b === null || !!a && !!b && a.id === b.id && a.revision === b.revision && a.sha256 === b.sha256;
}
export function apiDraftStale(draft: ApiDraft, source: ApiSource): boolean {
  return !sameApiVersion(draft.expected_version, source.profile?.expected_version as Version | null) ||
    !!source.connection && draft.connection_id !== source.connection.id;
}
export function apiDraftDirty(draft: ApiDraft, source: ApiSource): boolean {
  return draft.name !== source.profile?.name || JSON.stringify(draft.fields) !== JSON.stringify(source.fields) ||
    JSON.stringify(draft.identity_fields) !== JSON.stringify(source.identity_fields);
}
export function validateApiDraft(draft: ApiDraft): ApiDraftError[] {
  const errors: ApiDraftError[] = [];
  if (!draft.name.trim() || draft.name.length > 100) errors.push({ field: 'name', message: '来源名称需为1至100字符。' });
  const ids = draft.fields.map(f => f.target.id);
  draft.fields.forEach((field, index) => {
    if (!field.target.id.trim() || field.target.id.length > 100 || field.target.id.includes('\0') || ids.indexOf(field.target.id) !== index)
      errors.push({ field: `field-${index}`, message: `${field.source_field}：目标字段需非空、100字符以内且不重复。` });
    if (!field.target.label.trim() || field.target.label.length > 200) errors.push({ field: `label-${index}`, message: `${field.source_field}：显示名称需为1至200字符。` });
  });
  if (!draft.identity_fields.length || draft.identity_fields.length > 20 || new Set(draft.identity_fields).size !== draft.identity_fields.length ||
      draft.identity_fields.some(id => !draft.fields.some(f => f.target.id === id && f.target.type === 'identifier')))
    errors.push({ field: 'identity', message: '请选择1至20个标识字段组成共同唯一键。' });
  return errors;
}
export function changeApiField(draft: ApiDraft, index: number, target: Partial<ApiField['target']>): ApiDraft {
  const result = structuredClone(draft);const previous = result.fields[index].target.id;
  result.fields[index].target = { ...result.fields[index].target, ...target };
  if (target.id !== undefined && draft.fields[index].target.type === 'identifier') {
    const unambiguous = draft.fields.filter(f => f.target.id === previous).length === 1;
    result.identity_fields = unambiguous ? result.identity_fields.map(id => id === previous ? target.id! : id) : result.identity_fields.filter(id => id !== previous);
  }
  if (target.type === 'text') result.identity_fields = result.identity_fields.filter(id => id !== result.fields[index].target.id);
  return result;
}
export function restoreApiDraft(text: string | null, source: ApiSource, identifier: string): ApiDraft {
  const fallback = apiDraft(source, identifier);
  if (!text || text.length > 65536) return fallback;
  try {
    const value = JSON.parse(text) as ApiDraft;
    if (!value || typeof value.connection_id !== 'string' || !/^[0-9a-f-]{36}$/i.test(value.connection_id) ||
        typeof value.name !== 'string' || !Array.isArray(value.fields) || value.fields.length !== source.fields.length ||
        !Array.isArray(value.identity_fields) || value.identity_fields.some(k => typeof k !== 'string') ||
        value.fields.some((f, i) => !f || f.source_field !== source.fields[i].source_field || !f.target ||
          typeof f.target.id !== 'string' || typeof f.target.label !== 'string' || !['text','identifier'].includes(f.target.type) || typeof f.target.required !== 'boolean') ||
        value.expected_version !== null && (!value.expected_version || typeof value.expected_version.id !== 'string' ||
          !Number.isInteger(value.expected_version.revision) || typeof value.expected_version.sha256 !== 'string')) return fallback;
    return value;
  } catch { return fallback; }
}
