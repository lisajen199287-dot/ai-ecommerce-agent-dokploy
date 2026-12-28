import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { ArrowLeft, ArrowRight, Search, Pencil, Plus, FileText, History } from 'lucide-react';
import { Modal, PageHeader, Status } from '../components/Shared';
import type { Conversation } from '../model';
import type { ReplyProduct } from '../reply-model';
import type { SupportWorkspaceState } from '../handoff-model';
import { conditionNames, targetNames, templateAvailability, prepareTemplate, applyPreparedTemplate, saveQuickTemplate, changeHistoryAccess, historyPermissionKey, historySourceKey, searchHistory, historyPage, formatHistoryTime, literalRanges, emptyHistoryQuery,
  type InteractionState, type QuickTemplate, type PreparedTemplate, type HistoryQuery, type HistoryRecord } from '../interaction-model';

type Props = { state: SupportWorkspaceState; setState: Dispatch<SetStateAction<SupportWorkspaceState>>; conversation: Conversation; product: ReplyProduct; onSelectConversation: (id: string) => void; onOpenConversation: (id: string) => void; onOpenHandoff: () => void; onOpenCase: (id: string) => void; onSampleMessage: (unknownTime: boolean) => void };
const fieldNames: Record<string, string> = { title: '模板名称', body: '模板正文', condition: '适用条件', target: '使用后去向', keyword: '关键词', start: '起始日期', end: '结束日期', pageSize: '每页条数', timezone: '检索时区', scope: '会话范围', sort: '时间排序' };
function Errors({ errors, prefix }: { errors: Record<string, string>; prefix: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (Object.keys(errors).length) ref.current?.focus(); }, [errors]);
  if (!Object.keys(errors).length) return null;
  return <div className="interaction-errors" tabIndex={-1} ref={ref} role="alert"><strong>请修正以下内容</strong><ul>{Object.entries(errors).map(([key, value]) => <li key={key}><a href={'#' + prefix + key} onClick={event => { event.preventDefault(); document.getElementById(prefix + key)?.focus(); }}>{fieldNames[key] || key}：{value}</a></li>)}</ul></div>;
}
function Highlight({ text, keyword }: { text: string; keyword: string }) {
  const ranges = literalRanges(text, keyword), pieces = []; let cursor = 0;
  for (const [start, end] of ranges) { pieces.push(text.slice(cursor, start), <mark key={start}>{text.slice(start, end)}</mark>); cursor = end; }
  pieces.push(text.slice(cursor)); return <>{pieces}</>;
}
export function InteractionWorkspace({ state, setState, conversation, product, onSelectConversation, onOpenConversation, onOpenHandoff, onOpenCase, onSampleMessage }: Props) {
  const value = state.interaction;
  const update = (change: Partial<InteractionState> | ((current: InteractionState) => InteractionState)) => setState(current => ({ ...current, interaction: typeof change === 'function' ? change(current.interaction) : { ...current.interaction, ...change } }));
  const caseId = state.handoff.cases.filter(item => item.conversationId === conversation.id).at(-1)?.id || null;
  const context = { conversation, product, caseId };
  const [prepared, setPrepared] = useState<PreparedTemplate | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [editor, setEditor] = useState<QuickTemplate | null>(null);
  const [editorErrors, setEditorErrors] = useState<Record<string, string>>({});
  const [queryErrors, setQueryErrors] = useState<Record<string, string>>({});
  const [feedback, setFeedback] = useState('');
  const feedbackRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (feedback) { feedbackRef.current?.focus(); feedbackRef.current?.scrollIntoView({ block: 'nearest' }); } }, [feedback]);
  const selected = value.templates.find(item => item.id === value.selectedTemplateId) || value.templates[0];
  const filtered = value.templates.filter(item => `${item.title} ${item.body}`.toLocaleLowerCase().includes(value.templateSearch.toLocaleLowerCase()));
  const snapshot = value.snapshot?.permissionKey === historyPermissionKey(value.access, conversation.id) && value.access !== 'denied' ? value.snapshot : null;
  const page = snapshot ? historyPage(snapshot, value.page) : null;
  const record = snapshot ? value.selectedRecord : null;
  const queryDirty = !!snapshot && (JSON.stringify(value.query) !== JSON.stringify(snapshot.query) || (snapshot.query.scope === 'current' && snapshot.currentId !== conversation.id));
  const sourceDirty = !!snapshot && snapshot.sourceKey !== historySourceKey(state.conversations, value.access, conversation.id);
  const updateQuery = (change: Partial<HistoryQuery>) => update(current => ({ ...current, query: { ...current.query, ...change } }));
  function preview(template: QuickTemplate) {
    const result = prepareTemplate(template, context, crypto.randomUUID(), new Date().toISOString());
    if (result.error) { setFeedback(result.error); return; } setAcknowledged(false); setPreviewError(''); setPrepared(result.prepared);
  }
  function apply() {
    if (!prepared) return;
    const result = applyPreparedTemplate(state, prepared, context, acknowledged, new Date().toISOString());
    if (result.error) { setPreviewError(result.error); return; }
    setState(result.state); setPrepared(null); setAcknowledged(false);
    if (result.target === 'handoff') onOpenHandoff();
    else if (result.target === 'collaboration' && result.caseId) onOpenCase(result.caseId);
    else setFeedback(`已将「${prepared.template.title}」v${prepared.template.version}放入${prepared.conversationId}的草稿，旧草稿已保留；消息未发送。`);
  }
  function search() {
    const result = searchHistory(state.conversations, value.query, value.access, conversation.id, new Date().toISOString());
    setQueryErrors(result.errors);
    if (!result.snapshot) return;
    update({ snapshot: result.snapshot, page: 1 }); setFeedback('已检索当前可见的原始消息，结果保留为本次快照。');
  }
  function edit(template?: QuickTemplate) { setEditorErrors({}); setEditor(template ? structuredClone(template) : { id: crypto.randomUUID(), version: 1, title: '', body: '', condition: 'any', target: 'draft', enabled: true }); }
  function save() {
    if (!editor) return;
    const result = saveQuickTemplate(value, editor); setEditorErrors(result.errors);
    if (Object.keys(result.errors).length) return;
    update(result.state); setEditor(null); setFeedback('模板新版本已保存在本页内存；原版本和已用快照保留。');
  }
  const renderRecord = (item: HistoryRecord, detail = false) => <>
    <div className="interaction-record-meta"><strong>{item.name} · {item.conversationId}</strong><span>{item.from === 'customer' ? '顾客原始消息' : '坐席原始消息'}</span></div>
    <p className={detail ? 'interaction-original' : 'interaction-excerpt'}><Highlight text={item.text} keyword={snapshot?.query.keyword || ''} /></p>
    <small>{formatHistoryTime(item, snapshot?.query.timezone || 'UTC+08:00')}</small>
  </>;
  return <div className="interaction-workspace">
    <PageHeader title="快捷回复与记录" eyebrow="智能客服 / 会话工具" description="从当前会话核对模板，或翻查原始消息继续处理。" action={<button className="button secondary" onClick={() => onOpenConversation(conversation.id)}><ArrowLeft size={16} />返回当前会话</button>} />
    <div className="interaction-context"><label>当前会话<select aria-label="当前会话" value={conversation.id} onChange={event => { onSelectConversation(event.target.value); if (value.access === 'current_only') update({ snapshot: null, selectedRecord: null, page: 1 }); setFeedback(''); }}>{state.conversations.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id}</option>)}</select></label><div><strong>{conversation.subject}</strong><p>{product.english} · {conversation.ownership === 'pending' ? '待人工接管，草稿暂停' : conversation.ownership === 'human' ? '人工处理中，可手动准备草稿' : '待回复'}</p></div><Status tone={conversation.ownership === 'pending' ? 'warning' : 'neutral'}>{conversation.messages.length}条原始消息</Status></div>
    <p className="interaction-boundary">虚构会话与演示日期 · 本页仅保存内存快照 · 未连接真实历史数据</p>
    <div className="interaction-tabs" role="group" aria-label="会话工具视图"><button aria-pressed={value.tab === 'templates'} onClick={() => { update({ tab: 'templates' }); setFeedback(''); }}><FileText size={17} />快捷回复</button><button aria-pressed={value.tab === 'history'} onClick={() => { update({ tab: 'history' }); setFeedback(''); }}><History size={17} />历史消息</button></div>
    {feedback && <p className="interaction-feedback" ref={feedbackRef} tabIndex={-1} role="status">{feedback}</p>}
    {value.tab === 'templates' ? <>
      <div className="interaction-template-layout"><section className="interaction-template-list" aria-label="预设模板">
        <div className="interaction-section-title"><h2>预设模板</h2><button className="button secondary" onClick={() => edit()}><Plus size={16} />新建</button></div>
        <label className="interaction-search">搜索模板<input type="search" value={value.templateSearch} placeholder="名称或正文片段" onChange={event => update({ templateSearch: event.target.value })} /></label>
        {!filtered.length && <div className="empty-state"><p>未找到这个模板。</p><button className="button secondary" onClick={() => update({ templateSearch: '' })}>清空模板搜索</button></div>}
        {filtered.map(item => { const unavailable = templateAvailability(item, context); return <button key={item.id} className="interaction-template-row" aria-pressed={selected?.id === item.id} onClick={() => { update({ selectedTemplateId: item.id }); setFeedback(''); }}><span><strong>{item.title}</strong><small>v{item.version} · {targetNames[item.target]}</small></span><span className={unavailable ? 'interaction-unavailable' : 'interaction-available'}>{!item.enabled ? '已停用' : unavailable ? '需补充核对' : '可预览'}</span></button>; })}
      </section><section className="interaction-template-detail" aria-label="模板详情">
        {selected && <><div className="interaction-section-title"><div><p className="breadcrumb-label">TEMPLATE / v{selected.version}</p><h2>{selected.title}</h2></div><button className="button secondary" onClick={() => edit(selected)}><Pencil size={16} />修订模板</button></div>
          {!filtered.some(item => item.id === selected.id) && <p className="state-banner">当前模板不在搜索结果中，详情仍保留。</p>}
          <dl className="interaction-facts"><div><dt>适用条件</dt><dd>{conditionNames[selected.condition]}</dd></div><div><dt>使用后去向</dt><dd>{targetNames[selected.target]}</dd></div><div><dt>变量依据</dt><dd>当前会话及演示商品目录；身份与订单未核验</dd></div></dl>
          <p className="interaction-template-body">{selected.body}</p>
          <p className={templateAvailability(selected, context) ? 'interaction-caution' : 'interaction-condition'}>{templateAvailability(selected, context) || '当前条件可预览，使用前仍需核对原话和变量。'}</p>
          <div className="interaction-actions"><button className="button primary" onClick={() => preview(selected)}>预览并核对<ArrowRight size={16} /></button>{caseId && <button className="button secondary" onClick={() => onOpenCase(caseId)}>查看当前接续</button>}</div>
          <details className="interaction-template-revisions"><summary>模板旧版本 · {value.templateHistory.filter(item => item.id === selected.id).length}份</summary>{value.templateHistory.filter(item => item.id === selected.id).map(item => <div key={item.version}><strong>v{item.version} · {item.title}</strong><p className="interaction-template-body">{item.body}</p></div>)}</details><div className="interaction-current-draft"><h3>当前会话草稿 · 未发送</h3><p>{conversation.draft || '当前没有待用草稿。'}</p>{conversation.archivedDraft && <details><summary>上一份历史草稿</summary><p>{conversation.archivedDraft}</p></details>}</div>
        </>}
      </section></div>
      <details className="interaction-usage"><summary>模板使用记录 · {value.uses.length}条</summary><p>记录替换或打开流程的本地动作，不代表消息已发送、转接已提交。</p>{!value.uses.length && <p>尚未使用模板。预览与取消不会新增记录。</p>}{[...value.uses].reverse().map(item => <details key={item.prepared.id}><summary>{item.prepared.template.title} v{item.prepared.template.version} · {item.prepared.conversationId} · {targetNames[item.prepared.template.target]}</summary><p>{item.appliedAt} · 原模板和变量替换已固定</p><blockquote>{item.prepared.text}</blockquote>{item.prepared.previousDraft && <><strong>替换前草稿</strong><p>{item.prepared.previousDraft}</p></>}</details>)}</details>
    </> : <>
      <form className="interaction-history-form" onSubmit={event => { event.preventDefault(); search(); }} noValidate>
        <Errors errors={queryErrors} prefix="history-" />
        <div className="interaction-filter-grid"><label className="interaction-keyword">关键词<input id="history-keyword" type="search" maxLength={201} value={value.query.keyword} placeholder="原文片段，不区分英文大小写" onChange={event => updateQuery({ keyword: event.target.value })} aria-invalid={!!queryErrors.keyword} /></label>
          <label>起始日期<input id="history-start" aria-label="起始日期" type="text" placeholder="YYYY-MM-DD" inputMode="numeric" value={value.query.start} onChange={event => updateQuery({ start: event.target.value })} aria-invalid={!!queryErrors.start} />{queryErrors.start && <small className="field-error">{queryErrors.start}</small>}</label>
          <label>结束日期<input id="history-end" aria-label="结束日期" type="text" placeholder="YYYY-MM-DD" inputMode="numeric" value={value.query.end} onChange={event => updateQuery({ end: event.target.value })} aria-invalid={!!queryErrors.end} />{queryErrors.end && <small className="field-error">{queryErrors.end}</small>}</label>
          <label>检索时区<select id="history-timezone" value={value.query.timezone} onChange={event => updateQuery({ timezone: event.target.value as HistoryQuery['timezone'] })}><option>UTC+08:00</option><option>UTC</option></select></label>
          <label>会话范围<select id="history-scope" value={value.query.scope} onChange={event => updateQuery({ scope: event.target.value as HistoryQuery['scope'] })}><option value="all">全部可见会话</option><option value="current">仅当前会话</option></select></label>
          <label>时间排序<select id="history-sort" value={value.query.sort} onChange={event => updateQuery({ sort: event.target.value as HistoryQuery['sort'] })}><option value="newest">由新到旧</option><option value="oldest">由旧到新</option></select></label>
          <label>每页条数<input id="history-pageSize" aria-label="每页条数" type="number" min="1" max="50" step="1" value={value.query.pageSize} onChange={event => updateQuery({ pageSize: event.target.value })} aria-invalid={!!queryErrors.pageSize} />{queryErrors.pageSize && <small className="field-error">{queryErrors.pageSize}</small>}</label>
        </div><div className="interaction-filter-actions"><label className="interaction-check"><input type="checkbox" checked={value.query.includeUnknown} onChange={event => updateQuery({ includeUnknown: event.target.checked })} />含时间未知的消息（不参与日期判断）</label><button type="button" className="button secondary" onClick={() => { updateQuery(structuredClone(emptyHistoryQuery)); setQueryErrors({}); }}>重置条件</button><button className="button primary" type="submit" disabled={value.access === 'denied'}><Search size={16} />检索消息</button></div>
      </form>
      {value.access === 'denied' ? <div className="empty-state interaction-denied"><h2>当前场景无历史查看权限</h2><p>旧结果、详情及条数已隐藏。恢复可见范围后重新检索。</p></div> : !snapshot ? <div className="empty-state"><h2>检索可见的原始消息</h2><p>选择时间与关键词后检索。历史草稿和回复版本可在对应工作区查看。</p></div> : <>
        <div className="interaction-applied"><strong>已生效条件</strong><span>{snapshot.query.keyword ? `原文含“${snapshot.query.keyword}”` : '全部原文'}</span><span>{snapshot.query.start || '不限起始'} → {snapshot.query.end || '不限结束'} · {snapshot.query.timezone}</span><span>{snapshot.query.scope === 'current' ? `会话${snapshot.currentId}` : '全部可见会话'}</span><span>{snapshot.query.includeUnknown ? '含时间未知' : '排除时间未知'}</span></div>
        {(queryDirty || sourceDirty) && <p className="interaction-caution" role="status">{queryDirty ? '条件或当前会话已修改，' : ''}{sourceDirty ? '原始消息已变化，' : ''}下方仍为上次快照，请重新检索。</p>}
        <div className="interaction-history-layout"><section aria-label="消息检索结果"><div className="interaction-section-title"><h2>原始消息 · {snapshot.records.length}条</h2><span>可见来源：时间未知{snapshot.unknownCount}条 · 冲突隔离{snapshot.conflictCount}组</span></div>
          {!snapshot.records.length ? <div className="empty-state"><h3>没有符合条件的消息</h3><p>尝试缩短关键词、扩大日期范围，或包含时间未知的消息后重新检索。</p><button className="button secondary" onClick={() => updateQuery({ keyword: '', start: '', end: '', includeUnknown: true })}>放宽搜索条件</button></div> : page!.records.map(item => <button key={item.key} className="interaction-message-row" aria-pressed={record?.key === item.key} onClick={() => update({ selectedRecord: structuredClone(item) })}>{renderRecord(item)}</button>)}
          {!!page!.count && <div className="interaction-pagination" aria-label="历史消息分页"><button className="button secondary" disabled={page!.page <= 1} onClick={() => update({ page: page!.page - 1 })}>上一页</button><span>第{page!.page} / {page!.count}页</span><button className="button secondary" disabled={page!.page >= page!.count} onClick={() => update({ page: page!.page + 1 })}>下一页</button></div>}
        </section><aside className="interaction-history-detail" aria-label="原文审阅"><h2>原文审阅</h2>{record ? <>
          {!page!.records.some(item => item.key === record.key) && <p className="state-banner">所选原文不在当前页或筛选结果中，审阅内容仍保留。</p>}
          {renderRecord(record, true)}<dl className="interaction-source"><dt>来源实例</dt><dd>{record.instance} · 虚构样本</dd><dt>消息标识</dt><dd>{record.messageId}</dd><dt>完整时间</dt><dd>{record.occurredAt || `未知；原标签“${record.legacyTime}”不作为日期`}</dd></dl>
          <button className="button primary" onClick={() => onOpenConversation(record.conversationId)}>打开对应会话<ArrowRight size={16} /></button>
        </> : <p>选择一条消息，核对完整原文与来源，再回到会话继续处理。</p>}</aside></div>
      </>}
    </>}
    <details className="interaction-validation"><summary>本地验证场景</summary><p>以下设置仅用于验证界面状态，不是服务端权限设置；虚构日期也不代表Zendesk记录时间。</p><label>历史可见范围场景<select aria-label="历史可见范围场景" value={value.access} onChange={event => { update(current => changeHistoryAccess(current, event.target.value as InteractionState['access'])); setFeedback('历史可见场景已变化，请重新检索。'); }}><option value="all_demo">全部演示会话可见</option><option value="current_only">仅当前会话可见</option><option value="denied">拒绝查看历史</option></select></label><div className="interaction-actions"><button className="button secondary" onClick={() => { onSampleMessage(false); setFeedback('已追加一条带完整时间的虚构消息；上次检索和模板预览需重新核对。'); }}>追加带时间的虚构消息</button><button className="button secondary" onClick={() => { onSampleMessage(true); setFeedback('已追加一条时间未知的虚构消息；不会按原时间标签猜日期。'); }}>追加时间未知的虚构消息</button></div></details>
    {prepared && <Modal title="核对快捷回复" onClose={() => setPrepared(null)} wide><div className="interaction-preview"><Status>仅本地 · {targetNames[prepared.template.target]}</Status><h3>{prepared.template.title} v{prepared.template.version} · {prepared.conversationId}</h3><p><strong>适用条件：</strong>{conditionNames[prepared.template.condition]}；身份和订单仍未核验。</p><p><strong>当前最后一条原话：</strong>{prepared.latestMessage}</p><div className="interaction-preview-diff">{prepared.template.target === 'draft' && <section><h3>替换前草稿 · 未发送</h3><p>{prepared.previousDraft || '没有待用草稿'}</p></section>}<section><h3>{prepared.template.target === 'draft' ? '替换后草稿 · 未发送' : '流程核对说明'}</h3><p>{prepared.text}</p></section></div><p>商品依据来自演示目录；商品级库存不等于具体规格或送达承诺。使用记录会固定本次模板版本和变量替换。</p><label className="interaction-check"><input type="checkbox" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} />已核对适用条件和替换内容</label>{previewError && <p role="alert" className="interaction-errors">{previewError}</p>}</div><footer className="modal-footer"><button className="button secondary" onClick={() => setPrepared(null)}>取消</button><button className="button primary" onClick={apply}>{prepared.template.target === 'draft' ? '确认替换草稿' : '确认并打开流程'}</button></footer></Modal>}
    {editor && <Modal title={value.templates.some(item => item.id === editor.id) ? '修订快捷回复' : '新建快捷回复'} onClose={() => setEditor(null)} wide><form onSubmit={event => { event.preventDefault(); save(); }} noValidate><div className="interaction-editor"><Errors errors={editorErrors} prefix="template-" /><label>模板名称<input id="template-title" value={editor.title} maxLength={81} onChange={event => setEditor({ ...editor, title: event.target.value })} aria-invalid={!!editorErrors.title} /></label><div className="interaction-editor-options"><label>适用条件<select id="template-condition" value={editor.condition} onChange={event => setEditor({ ...editor, condition: event.target.value as QuickTemplate['condition'] })}>{Object.entries(conditionNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label><label>使用后去向<select id="template-target" value={editor.target} onChange={event => setEditor({ ...editor, target: event.target.value as QuickTemplate['target'] })}>{Object.entries(targetNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label></div><label>模板正文<textarea id="template-body" aria-label="模板正文" rows={7} value={editor.body} maxLength={4001} onChange={event => setEditor({ ...editor, body: event.target.value })} aria-invalid={!!editorErrors.body} />{editorErrors.body && <small className="field-error">{editorErrors.body}</small>}</label><p className="interaction-variable-help">仅支持变量：{'{{customer_name}}、{{product_name}}、{{product_sku}}、{{stock_quantity}}、{{conversation_id}}'}。没有变量值时会阻止使用。</p><label className="interaction-check"><input type="checkbox" checked={editor.enabled} onChange={event => setEditor({ ...editor, enabled: event.target.checked })} />启用模板</label><p>保存为新版本，旧版本及使用记录继续保留。这里只准备文本或打开已登记流程。</p></div><footer className="modal-footer"><button type="button" className="button secondary" onClick={() => setEditor(null)}>取消</button><button className="button primary" type="submit">保存模板版本</button></footer></form></Modal>}
  </div>;
}
