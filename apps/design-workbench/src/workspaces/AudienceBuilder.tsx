import { useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { AlertCircle, Check, ChevronRight, Download, Plus, RefreshCw, Save, ShieldCheck, Trash2, Users } from 'lucide-react';
import { Modal, PageHeader, Status } from '../components/Shared';
import { ExportDownloadPanel } from '../components/ExportDownloadPanel';
import type { ExportInput } from '../design-export';
import {
  buildAudiencePackage, calculateAudience, audienceSnapshotCurrent, defaultAudienceSource,
  validateAudience, type AudienceDraft, type AudienceState,
  type AudienceVersion, type Rule, type RuleField,
} from '../audience-model';

const fieldNames: Record<RuleField, string> = {
  tag: '用户标签', country: '国家/地区', orders: '购买次数', recency: '最近购买间隔',
};
const defaults: Record<RuleField, string> = { tag: '户外兴趣', country: 'US', orders: '1', recency: '30' };
const makeRule = (): Rule => ({ id: crypto.randomUUID(), field: 'tag', op: 'eq', value: '户外兴趣', negate: false });

export function AudienceBuilder({ state, setState, notify, sourceIsCurrent = true, onOpenProfiles }: {
  state: AudienceState; setState: Dispatch<SetStateAction<AudienceState>>; notify: (text: string) => void; sourceIsCurrent?: boolean; onOpenProfiles?: () => void;
}) {
  const { draft, snapshot, versions } = state;
  const source = state.source || defaultAudienceSource;
  const calculatedTags = [...new Set(source.profiles.flatMap(profile => profile.tagResults ? Object.keys(profile.tagResults) : profile.tags || []))];
  const tagOptions = [...new Set([...calculatedTags, ...draft.groups.flatMap(group => group.rules.filter(rule => rule.field === 'tag').map(rule => rule.value))])];
  const countryOptions = [...new Set([...source.profiles.flatMap(profile => profile.country ? [profile.country] : []), ...draft.groups.flatMap(group => group.rules.filter(rule => rule.field === 'country').map(rule => rule.value))])];
  const newRule = (): Rule => ({ ...makeRule(), value: calculatedTags[0] || '未计算标签' });
  const [attempted, setAttempted] = useState(false);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [exporting, setExporting] = useState<AudienceVersion | null>(null);
  const [loadingVersion, setLoadingVersion] = useState<AudienceVersion | null>(null);
  const exportRequest = useMemo<ExportInput | null>(() => { const value = exporting && buildAudiencePackage(exporting, source, sourceIsCurrent); return value ? { kind: 'audience_demo', filename: `aiec-demo-audience-v${exporting!.version}.json`, content: JSON.stringify(value, null, 2) } : null; }, [exporting, source, sourceIsCurrent]);
  const errorRef = useRef<HTMLDivElement>(null);
  const errors = validateAudience(draft);
  const stale = !sourceIsCurrent || !!snapshot && !audienceSnapshotCurrent(draft, snapshot, source, sourceIsCurrent);
  const savedCurrent = [...versions].reverse().find(version => audienceSnapshotCurrent(draft, version.snapshot, source, sourceIsCurrent));
  const changeDraft = (change: (current: AudienceDraft) => AudienceDraft) =>
    setState(current => ({ ...current, draft: change(current.draft) }));
  const changeRule = (groupId: string, ruleId: string, patch: Partial<Rule>) =>
    changeDraft(current => ({ ...current, groups: current.groups.map(group => group.id === groupId
      ? { ...group, rules: group.rules.map(rule => rule.id === ruleId ? { ...rule, ...patch } : rule) } : group) }));
  const preview = () => {
    setAttempted(true);
    if (!sourceIsCurrent) { notify('画像来源已过期，请核对最新输入并重新带入画像。'); return; }
    if (Object.keys(errors).length) {
      requestAnimationFrame(() => errorRef.current?.focus()); return;
    }
    setState(current => ({ ...current, snapshot: calculateAudience(current.draft, source.profiles, source) }));
    notify(`已按当前来源计算${source.profiles.length}个虚构样本。`);
  };
  const save = () => {
    if (!snapshot || stale) return;
    if (savedCurrent) { notify('这组规则已有保存版本。'); return; }
    setState(current => ({ ...current, versions: [...current.versions, {
      id: 'AUD-DEMO-01', version: current.versions.length + 1,
      snapshot: structuredClone(snapshot),
    }] }));
    notify('人群规则已保存在本地预览。');
  };
  const restore = (version: AudienceVersion) => {
    setState(current => ({ ...current, draft: structuredClone(version.snapshot.draft), snapshot: structuredClone(version.snapshot) }));
    setAttempted(false); setTouched({}); setLoadingVersion(null);
    notify(`已载入人群版本${version.version}。`);
  };


  return <>
    <PageHeader title="受众圈选" eyebrow="广告投放 / 受众圈选与人群包"
      description="把条件写清楚，再核对匹配对象与输出范围。"
      action={<button className="button primary" disabled={!sourceIsCurrent} onClick={preview}><Users size={17} />预览样本人群</button>} />
    <div className="scope-toolbar"><div><span className="scope-label">样本来源</span><strong>{source.profiles.length}名虚构消费者</strong></div><div><span className="scope-label">数据版本</span><strong>{source.provenance ? `画像v${source.provenance.runVersion} / 输入${source.provenance.inputVersion}` : source.version}</strong></div><div className="toolbar-tail"><ShieldCheck size={15} />真实用户池尚未接入</div></div>
    {onOpenProfiles && <div className="evidence-note audience-source"><button className="text-button" onClick={onOpenProfiles}>核对标签与画像来源<ChevronRight size={15} /></button><span>{sourceIsCurrent ? source.provenance ? `规则v${source.provenance.policyVersion} / 数据截至${source.provenance.asOf}` : '当前为独立虚构受众样例，可从画像页带入计算结果。' : '最新输入、规则或窗口已变化；旧来源保留审阅，计算、保存和导出已停用。请重新核对并带入当前画像。'}</span></div>}
    <div className="audience-layout">
      <section className="audience-editor" aria-label="圈选条件编辑">
        {attempted && Object.keys(errors).length > 0 && <div ref={errorRef} className="error-summary" role="alert" tabIndex={-1} aria-label="请修正圈选条件">
          <h2>先修正条件，再计算人群</h2>
          {Object.entries(errors).map(([key, message]) => <button key={key} onClick={() => document.getElementById(`audience-${key}`)?.focus()}>{message}</button>)}
        </div>}
        <label className="form-field audience-name" htmlFor="audience-name">人群名称<input id="audience-name" maxLength={80}
          value={draft.name} onChange={event => changeDraft(current => ({ ...current, name: event.target.value }))}
          onBlur={() => setTouched(current => ({ ...current, name: true }))}
          aria-invalid={(attempted || touched.name) && !!errors.name} aria-describedby={errors.name && (attempted || touched.name) ? 'audience-name-error' : undefined} />
          {errors.name && (attempted || touched.name) && <small className="field-error" id="audience-name-error">{errors.name}</small>}
        </label>
        <div className="logic-control"><span>条件组之间</span><label><span className="sr-only">条件组之间的关系</span><select value={draft.mode} onChange={event => changeDraft(current => ({ ...current, mode: event.target.value as 'all' | 'any' }))}><option value="all">满足全部条件组（与）</option><option value="any">满足任一条件组（或）</option></select></label></div>
        <div className="rule-groups">{draft.groups.map((group, groupIndex) => <div className="rule-group-wrap" key={group.id}>
          {groupIndex > 0 && <span className="group-connector">{draft.mode === 'all' ? '并且' : '或者'}</span>}
          <fieldset className="rule-group"><legend>条件组 {groupIndex + 1}</legend>
            <div className="rule-group-heading"><label><span className="sr-only">条件组{groupIndex + 1}内部关系</span><select value={group.mode} onChange={event => changeDraft(current => ({ ...current, groups: current.groups.map(item => item.id === group.id ? { ...item, mode: event.target.value as 'all' | 'any' } : item) }))}><option value="all">以下条件全部满足</option><option value="any">以下条件任一满足</option></select></label>
              <button className="icon-button" aria-label={`移除条件组${groupIndex + 1}`} disabled={draft.groups.length === 1} onClick={() => changeDraft(current => ({ ...current, groups: current.groups.filter(item => item.id !== group.id) }))}><Trash2 size={15} /></button></div>
            {group.rules.map((rule, ruleIndex) => <div className="rule-row-wrap" key={rule.id}>
              {ruleIndex > 0 && <span className="rule-connector">{group.mode === 'all' ? '且' : '或'}</span>}
              <div className="rule-row">
                <label className="rule-field"><span>字段</span><select aria-label={`第${groupIndex + 1}组第${ruleIndex + 1}个字段`} value={rule.field} onChange={event => { const field = event.target.value as RuleField; changeRule(group.id, rule.id, { field, op: field === 'orders' || field === 'recency' ? 'gte' : 'eq', value: field === 'tag' ? calculatedTags[0] || '未计算标签' : field === 'country' ? countryOptions[0] || '未知地区' : defaults[field] }); }}>{Object.entries(fieldNames).map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>
                <label className="rule-operator"><span>比较</span><select aria-label={`第${groupIndex + 1}组第${ruleIndex + 1}个比较`} value={rule.op} onChange={event => changeRule(group.id, rule.id, { op: event.target.value as Rule['op'] })}><option value="eq">{rule.field === 'tag' ? '包含' : '等于'}</option>{(rule.field === 'orders' || rule.field === 'recency') && <><option value="gte">至少</option><option value="lte">至多</option></>}</select></label>
                <label className="rule-value"><span>{rule.field === 'recency' ? '间隔 / 天' : '条件值'}</span>
                  {rule.field === 'tag' || rule.field === 'country' ? <select id={`audience-${rule.id}`} aria-label={`第${groupIndex + 1}组第${ruleIndex + 1}个值`} value={rule.value} onChange={event => changeRule(group.id, rule.id, { value: event.target.value })}>{(rule.field === 'tag' ? tagOptions : countryOptions).map(value => <option value={value} key={value}>{value}{rule.field === 'tag' && !calculatedTags.includes(value) ? '（本来源未计算）' : ''}</option>)}</select>
                    : <input id={`audience-${rule.id}`} aria-label={`第${groupIndex + 1}组第${ruleIndex + 1}个值`} type="number" min="0" step="1" value={rule.value} onChange={event => changeRule(group.id, rule.id, { value: event.target.value })} onBlur={() => setTouched(current => ({ ...current, [rule.id]: true }))} aria-invalid={(attempted || touched[rule.id]) && !!errors[rule.id]} aria-describedby={errors[rule.id] && (attempted || touched[rule.id]) ? `audience-error-${rule.id}` : undefined} />}
                </label>
                <label className="rule-negate"><input type="checkbox" checked={rule.negate} onChange={event => changeRule(group.id, rule.id, { negate: event.target.checked })} />排除</label>
                <button className="icon-button" aria-label={`移除第${groupIndex + 1}组第${ruleIndex + 1}个条件`} disabled={group.rules.length === 1} onClick={() => changeDraft(current => ({ ...current, groups: current.groups.map(item => item.id === group.id ? { ...item, rules: item.rules.filter(row => row.id !== rule.id) } : item) }))}><Trash2 size={15} /></button>
              </div>
              {errors[rule.id] && (attempted || touched[rule.id]) && <p className="field-error" id={`audience-error-${rule.id}`}>{errors[rule.id]}</p>}
            </div>)}
            <button className="text-button" disabled={group.rules.length >= 8} onClick={() => changeDraft(current => ({ ...current, groups: current.groups.map(item => item.id === group.id ? { ...item, rules: [...item.rules, newRule()] } : item) }))}><Plus size={15} />增加条件</button>
          </fieldset>
        </div>)}</div>
        <button className="button secondary" disabled={draft.groups.length >= 5} onClick={() => changeDraft(current => ({ ...current, groups: [...current.groups, { id: crypto.randomUUID(), mode: 'all', rules: [newRule()] }] }))}><Plus size={16} />增加条件组</button>
        <p className="editor-footnote">未知字段保留“待核验”，不会因为勾选“排除”就被判定符合条件。最多5组，每组8个条件。</p>
      </section>
      <aside className="audience-preview" aria-label="人群计算结果">
        <div className="section-heading"><h2>样本预览</h2><Status tone={stale ? 'attention' : 'neutral'}>{stale ? '来源或条件已改变' : snapshot ? '样本已计算' : '尚未计算'}</Status></div>
        {stale && <div className="inline-notice"><RefreshCw size={16} /><p>以下为上次结果。需使用当前有效来源重新计算，才能保存或输出。</p></div>}
        {snapshot ? <><div className="audience-count"><strong>{snapshot.matched.length}</strong><span>个样本匹配上次规则</span></div>
          <dl className="audience-count-detail"><div><dt>字段不足，待核验</dt><dd>{snapshot.unknown.length}</dd></div><div><dt>许可为否或未知，暂不输出</dt><dd>{snapshot.excludedForConsent.length}</dd></div><div><dt>演示包可输出</dt><dd>{snapshot.eligible.length}</dd></div></dl>
          <div className="audience-sample-list"><h3>匹配样本</h3>{snapshot.matched.length ? snapshot.matched.map(profile => <div key={profile.id}><span>{profile.id}<small>{profile.country || '国家待核验'} / {profile.orders ?? '未知'}次购买</small></span><Status tone={profile.advertisingConsent === true ? 'success' : 'attention'}>{profile.advertisingConsent === true ? '可入演示包' : '暂不输出'}</Status></div>) : <p className="muted">当前条件没有匹配样本。可以扩大条件范围，或检查“与/或”关系。</p>}</div>
        </> : <div className="audience-initial"><Users size={28} /><h3>先预览，再保存</h3><p>结果将来自当前来源的{source.profiles.length}名虚构消费者，真实用户池仍待接入。匹配人数尚未计算。</p></div>}
        <div className="audience-save-actions"><button className="button primary full-width" disabled={!snapshot || stale} onClick={save}><Save size={16} />{savedCurrent ? '规则已有保存版本' : '保存人群规则'}</button><button className="button secondary full-width" disabled={!savedCurrent || stale} onClick={() => savedCurrent && setExporting(savedCurrent)}><Download size={16} />下载演示包</button><p>导出以已保存版本为准，仅包含虚构ID。</p></div>
        <div className="audience-history"><h3>已保存版本</h3>{versions.length ? [...versions].reverse().map(version => <button key={version.version} onClick={() => savedCurrent ? restore(version) : setLoadingVersion(version)}><span><strong>{version.snapshot.draft.name}</strong><small>版本{version.version} / {version.snapshot.eligible.length}个演示ID</small></span><ChevronRight size={15} /></button>) : <p>计算后保存，便于下次复用。</p>}</div>
      </aside>
    </div>
    <div className="evidence-note audience-source"><ShieldCheck size={17} /><span>来源版本：{source.version}。条件计算与许可处理只用于设计验证，不代表任何广告平台的实际匹配、鉴权或投放能力。</span></div>
    {exporting && <Modal title="核对演示人群包" onClose={() => setExporting(null)}><div className="modal-body"><Status>虚构样本 / 本地下载</Status><h3>{exporting.snapshot.draft.name}</h3><dl className="review-facts"><div><dt>规则版本</dt><dd>{exporting.version}</dd></div><div><dt>输出条数</dt><dd>{exporting.snapshot.eligible.length}</dd></div><div><dt>格式</dt><dd>JSON / 演示ID</dd></div></dl><div className="package-preview">{exporting.snapshot.eligible.map(profile => <span key={profile.id}>{profile.id}</span>)}</div><div className="inline-notice"><AlertCircle size={17} /><p>此包仅验证输出结构，不适用于实际投放。平台上传、用户鉴权、匹配率和真实许可校验尚未接入。</p></div>{!exportRequest && <p className="field-error" role="alert">该保存版本与当前有效来源不一致，不能下载。请返回核对当前画像和圈选条件。</p>}{exportRequest && <ExportDownloadPanel request={exportRequest} downloadLabel="下载JSON演示包" notify={notify} />}</div><footer className="modal-footer"><button className="button secondary" onClick={() => setExporting(null)}>返回规则</button></footer></Modal>}
    {loadingVersion && <Modal title="载入已保存的规则" onClose={() => setLoadingVersion(null)}><div className="modal-body"><p>当前编辑与保存版本不同。载入版本{loadingVersion.version}将替换当前未保存的条件。</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setLoadingVersion(null)}>继续编辑当前条件</button><button className="button primary" onClick={() => restore(loadingVersion)}><Check size={16} />载入版本</button></footer></Modal>}
  </>;
}
