import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, RefreshCw, Save } from 'lucide-react';
import { command, localRequest, mergeShopifyState, type Connection, type Job, type Session, type Version } from '../local-api';
import { apiDraft, apiDraftKey, apiDraftDirty, apiDraftStale, changeApiField, restoreApiDraft, validateApiDraft, connectionReadScope, connectionSourceLabel, connectionResourceKey,
  type ApiDraft, type ApiDraftError, type ApiSource } from '../local-api-source';
import { rawKindLabels, type RawKind } from '../local-datasets';

type Props = { session: Session; workspace: string; disabled: boolean; onChanged: () => Promise<void>;
  onChoose: (id: string) => Promise<void>; onCancel: (job: Job) => Promise<void> };

export function LocalApiConnections(props: Props) { return <ApiSources key={props.workspace} {...props} />; }
function ApiSources(props: Props) {
  const [sources, setSources] = useState<ApiSource[]>([]);
  const [selected, setSelected] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [offline, setOffline] = useState(false);
  const refreshRef = useRef<() => Promise<ApiSource[]>>(async () => []);
  const changed = useRef(props.onChanged);changed.current = props.onChanged;
  const seen = useRef(new Map<string, string>());
  useEffect(() => {
    let live = true, request = 0;
    const refresh = async () => {
      const current = ++request;
      try {
        const next = await localRequest<{ items: ApiSource[] }>('/local/workspaces/' + props.workspace + '/api-sources', props.session.token);
        if (!live || current !== request) return [];
        setSources(old => next.items.map(v => mergeShopifyState(old.find(s => s.id === v.id) || null, v) as ApiSource));
        setSelected(old => next.items.some(v => v.id === old) ? old : next.items[0]?.id || '');setLoaded(true);setOffline(false);
        let terminal = false;
        for (const item of next.items) {
          const job = item.latest_job;
          if (job && ['succeeded','failed','cancelled'].includes(job.state) && seen.current.get(item.id) !== job.id + ':' + job.revision) {
            seen.current.set(item.id, job.id + ':' + job.revision);terminal = true;
          }
        }
        if (terminal) await changed.current();
        return next.items;
      } catch (error) { if (live && current === request) setOffline(true);throw error; }
    };
    refreshRef.current = refresh;void refresh().catch(() => {});
    const timer = setInterval(() => { if (!document.hidden) void refresh().catch(() => {}); }, 1500);
    return () => { live = false;request++;clearInterval(timer); };
  }, [props.workspace, props.session.token]);
  const source = sources.find(v => v.id === selected);
  return <section className="local-shopify local-api-sources" aria-labelledby="local-api-heading">
    <div className="section-heading"><div><p className="local-eyebrow">数据库、API与CSV · 只读接入</p><h2 id="local-api-heading">从已登记来源读取</h2></div><button className="icon-button" aria-label="刷新资料来源" onClick={() => void refreshRef.current().catch(() => {})}><RefreshCw size={17} /></button></div>
    {!loaded ? <p role="status">{offline ? '资料来源暂时无法读取，请刷新重试。' : '正在核对资料来源…'}</p> : !source ? <p>当前经营空间尚未保存来源连接。可以先登记下方CSV，或由管理员登记数据库与API来源。</p> : <>
      <label className="local-api-picker">资料来源<select value={selected} onChange={event => setSelected(event.target.value)}>{sources.map(item => <option key={item.id} value={item.id}>{String(item.profile?.name)}</option>)}</select></label>
      <ApiSourceEditor key={source.id} {...props} source={source} offline={offline} refresh={() => refreshRef.current()} />
    </>}
    {offline && loaded && <p role="status" className="field-error">来源状态暂未更新。已知结果与编辑内容保留，恢复后会继续核对。</p>}
  </section>;
}

function ApiSourceEditor({ source, session, workspace, disabled, offline, refresh, onChanged, onChoose, onCancel }: Props & {
  source: ApiSource; offline: boolean; refresh: () => Promise<ApiSource[]>;
}) {
  const [draft, setDraft] = useState<ApiDraft>(() => {
    try { return restoreApiDraft(localStorage.getItem(apiDraftKey(workspace, source.id)), source, crypto.randomUUID()); }
    catch { return apiDraft(source, crypto.randomUUID()); }
  });
  const [errors, setErrors] = useState<ApiDraftError[]>([]);
  const [failure, setFailure] = useState('');const [message, setMessage] = useState('');
  const [saving, setSaving] = useState(false);const [draftWarning, setDraftWarning] = useState(false);
  const [maximum, setMaximum] = useState('500');
  const guard = useRef(false);const epoch = useRef(0);const errorRef = useRef<HTMLDivElement>(null);
  useEffect(() => () => { epoch.current++; }, []);
  useEffect(() => { try { localStorage.setItem(apiDraftKey(workspace, source.id), JSON.stringify(draft));setDraftWarning(false); } catch { setDraftWarning(true); } }, [draft, workspace, source.id]);
  useEffect(() => { if (failure || errors.length) errorRef.current?.focus({ preventScroll: true }); }, [failure, errors]);
  const base = '/v1/workspaces/' + workspace;
  const prefix = 'api-' + source.id + '-';
  const dirty = apiDraftDirty(draft, source);const stale = apiDraftStale(draft, source);
  const blocked = disabled || saving || !!source.active_job || offline;
  const edit = (value: ApiDraft) => { setDraft(value);setErrors([]);setFailure('');setMessage(''); };
  const act = async (kind: 'save' | 'probe' | 'read' | 'cancel') => {
    if (guard.current || disabled || offline || kind !== 'cancel' && source.active_job) return;
    const issues = kind === 'save' ? validateApiDraft(draft) : [];
    if (kind === 'read' && (!Number.isInteger(Number(maximum)) || Number(maximum) < 1 || Number(maximum) > 500)) issues.push({ field:'maximum',message:'读取上限需为1至500的整数。' });
    if (issues.length) { setErrors(issues);return; }
    if (kind !== 'cancel' && (stale || kind !== 'save' && (dirty || !source.connection))) { setFailure('请先保存当前配置；若配置已变化，可载入当前配置后再编辑。');return; }
    const current = epoch.current;guard.current = true;setSaving(true);setErrors([]);setFailure('');setMessage('');
    try {
      if (kind === 'save') {
        let mapping = source.profile!.mapping_version;
        if (JSON.stringify(draft.fields) !== JSON.stringify(source.fields) || JSON.stringify(draft.identity_fields) !== JSON.stringify(source.identity_fields)) {
          const saved = await command<{ definition: { version: Version } }>(base + '/business-policies', session.token,
            { name: draft.name.slice(0,90) + '字段映射', purpose:'analytics',definition:{kind:'field_mapping',dataset_kind:source.dataset_kind,fields:draft.fields,identity_fields:draft.identity_fields} });
          mapping = saved.definition.version;
        }
        if (current !== epoch.current) return;
        await command<{ data: { connection: Connection } }>(base + '/connections/' + draft.connection_id, session.token,
          { ...source.profile, name:draft.name, mapping_version:mapping, expected_version:draft.expected_version }, 'PUT');
        if (current !== epoch.current) return;
        const next = (await refresh()).find(v => v.id === source.id);
        if (current === epoch.current && next) setDraft(apiDraft(next, draft.connection_id));
        if (current === epoch.current) setMessage('配置已保存。可验证当前来源读取。');
      } else if (kind === 'cancel') {
        if (source.active_job) await onCancel(source.active_job);
        await refresh();
      } else {
        const connection = source.connection!;
        await command<Job>(kind === 'probe' ? base + '/connections/' + connection.id + ':test' : base + '/datasets', session.token,
          kind === 'probe' ? { expected_connection_revision:connection.revision,required_capabilities:[connectionReadScope(source)] } :
          { name:draft.name,dataset_kind:source.dataset_kind,source:{mode:'connection',connection_id:connection.id,expected_connection_revision:connection.revision,resource_key:connectionResourceKey(source),window:null},
            mapping_version:source.profile!.mapping_version,purpose:'analytics',maximum_records:Number(maximum) });
        if (current !== epoch.current) return;
        setMessage('任务已保存，后台状态会持续更新。');await refresh();await onChanged();
      }
    } catch (error) { if (current === epoch.current) { setFailure(error instanceof Error ? error.message : '操作未完成，输入已保留。');void refresh().catch(() => {}); } }
    finally { if (current === epoch.current) { guard.current = false;setSaving(false); } }
  };
  const fieldError = (id: string) => errors.find(v => v.field === id)?.message;
  const job = source.latest_job;const ready = source.connection?.phase === 'verified';
  return <div aria-busy={saving || !!source.active_job}>
    <p className="local-api-source-address">{connectionSourceLabel(source)}</p>
    <p>{rawKindLabels[source.dataset_kind as RawKind] || source.dataset_kind} · {source.profile?.connector !== 'csv' || source.origin === 'fictional' ? '明确虚构测试资料' : '上传测试资料 · 保留原来源分类'} · {ready ? '当前配置读取已验证' : source.connection?.phase === 'failed' ? '上次读取未成功' : '当前配置待验证'}</p>
    {(failure || errors.length > 0) && <div role="alert" tabIndex={-1} ref={errorRef} className="local-source-failure"><strong>请核对后重试</strong>{failure && <p>{failure}</p>}<ul>{errors.map(error => <li key={error.field}><a href={'#' + prefix + error.field} onClick={event => { event.preventDefault();document.getElementById(prefix + error.field)?.focus(); }}>{error.message}</a></li>)}</ul></div>}
    <fieldset className="local-api-edit" disabled={blocked}><legend>连接名称与字段映射</legend>
      <label>连接名称<input id={prefix+'name'} value={draft.name} maxLength={100} aria-invalid={!!fieldError('name')} onChange={event => edit({...draft,name:event.target.value})} />{fieldError('name') && <span className="field-error">{fieldError('name')}</span>}</label>
      <p id={prefix+'identity'} tabIndex={-1}>原始值按文字或标识保留；共同唯一键用于识别记录，可以包含多个标识字段。</p>
      {fieldError('identity') && <p className="field-error">{fieldError('identity')}</p>}
      {draft.fields.map((field,index) => <div className="local-api-field" key={field.source_field} role="group" aria-label={field.source_field+'字段映射'}>
        <strong>{field.source_field}</strong>
        <label>目标字段<input id={prefix+'field-'+index} aria-label={field.source_field+'的目标字段'} value={field.target.id} maxLength={100} aria-invalid={!!fieldError('field-'+index)} onChange={event => edit(changeApiField(draft,index,{id:event.target.value}))} />{fieldError('field-'+index) && <span className="field-error">{fieldError('field-'+index)}</span>}</label>
        <label>显示名称<input id={prefix+'label-'+index} aria-label={field.source_field+'的显示名称'} value={field.target.label} maxLength={200} aria-invalid={!!fieldError('label-'+index)} onChange={event => edit(changeApiField(draft,index,{label:event.target.value}))} />{fieldError('label-'+index) && <span className="field-error">{fieldError('label-'+index)}</span>}</label>
        <label>原始类型<select value={field.target.type} onChange={event => edit(changeApiField(draft,index,{type:event.target.value as 'text'|'identifier'}))}><option value="text">文字</option><option value="identifier">标识</option></select></label>
        <label className="local-api-check"><input type="checkbox" checked={field.target.required} onChange={event => edit(changeApiField(draft,index,{required:event.target.checked}))} />必填</label>
        <label className="local-api-check"><input type="checkbox" disabled={field.target.type !== 'identifier'} checked={draft.identity_fields.includes(field.target.id)} onChange={event => edit({...draft,identity_fields:event.target.checked ? [...draft.identity_fields,field.target.id] : draft.identity_fields.filter(v => v !== field.target.id)})} />作为共同唯一键</label>
      </div>)}
    </fieldset>
    {stale && <p role="status" className="field-error">已保存配置发生变化，当前草稿保留。载入当前配置后可重新编辑。</p>}
    {dirty && !stale && <p role="status">有未保存的字段或名称变更。保存并验证后可读取资料。</p>}
    <div className="local-shopify-actions"><button className="button secondary" disabled={blocked} onClick={() => edit(apiDraft(source,draft.connection_id))}>载入当前配置</button><button className="button primary" disabled={blocked || stale} onClick={() => void act('save')}><Save size={16} />保存配置</button><button className="button secondary" disabled={blocked || dirty || stale || !source.connection} onClick={() => void act('probe')}><RefreshCw size={16} />验证读取</button></div>
    <div className="local-api-read"><label>本次记录上限<input id={prefix+'maximum'} type="number" min={1} max={500} step={1} value={maximum} disabled={blocked} aria-invalid={!!fieldError('maximum')} onChange={event => {setMaximum(event.target.value);setErrors([]);}} /></label><button className="button primary" disabled={blocked || dirty || stale || !ready} onClick={() => void act('read')}><ArrowDownToLine size={16} />读取并保存资料</button></div>
    {fieldError('maximum') && <p className="field-error">{fieldError('maximum')}</p>}
    <p className="local-table-help">超出上限或字段不符时整次失败，旧版本保留。这里的读取验证不授予生产用途。</p>
    {source.active_job && <div className="local-source-active" role="status"><span>{source.active_job.operation_id === 'testConnection' ? '验证读取' : '读取资料'} · {source.active_job.state === 'queued' ? '等待后台处理' : '后台处理中'}</span><button className="button secondary" disabled={disabled || saving || offline} onClick={() => void act('cancel')}>停止本次任务</button></div>}
    {job?.state === 'failed' && <div className="local-source-failure"><strong>本次读取未成功</strong>{job.problems.map((p,i)=><p key={i}>{p.detail}</p>)}<p>可在后台任务中查看并重试，历史版本仍保留。</p></div>}
    {job?.state === 'cancelled' && <p role="status">本次任务已停止，历史版本保留。</p>}
    {source.latest_dataset && <div className="local-shopify-latest"><div><strong>最近保存 {source.latest_dataset.count} 条记录</strong><p>{new Date(source.latest_dataset.observed_at).toLocaleString()} · 固定资料版本</p></div><button className="button quiet" disabled={disabled || saving} onClick={() => void onChoose(source.latest_dataset!.version.id)}>查看来源已保存资料</button></div>}
    {message && <p role="status" className="local-progress">{message}</p>}
    {draftWarning && <p role="status">浏览器暂未保存草稿，本页编辑仍保留；离开前请先保存配置。</p>}
  </div>;
}
