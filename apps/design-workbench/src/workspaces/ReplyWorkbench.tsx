import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { ArrowLeft, ArrowRight, BookOpen, CheckCheck, ClipboardList, FileText, History, MessageSquare, Pencil, Save } from 'lucide-react';
import { Modal, PageHeader, Status } from '../components/Shared';
import type { Conversation } from '../model';
import { checkReply, emptyReplyDraft, fallbackReplyToText, generateDemoReply, latestReplyFeedback, loadReplyVersion, mediaReadiness, replyContentKey, replyContext, replyContextKey, replyDirty, replyFeedbackSummary, replyInputKey, saveReplyVersion, validateReplyFeedback,
  type Rating, type ReplyDraft, type ReplyFeedback, type ReplyProduct, type ReplySettings, type ReplyVersion, type ReplyWorkspaceState } from '../reply-model';

type Pending = { kind: 'generate' } | { kind: 'load' | 'select' | 'use'; id: string };
type FeedbackInput = Pick<ReplyFeedback, 'quality' | 'relevance' | 'comment'>;
const freshFeedback = (): FeedbackInput => ({ quality: 'unrated', relevance: 'unrated', comment: '' });
const ratingNames = { positive: '符合', negative: '需要改进', unrated: '未评审' };

export function ReplyWorkbench({ state, setState, conversation, product, conversations, onSelectConversation, onUseReply, onSampleMessage, onBack, notify, reviewVersions = {} }: {
  reviewVersions?: Record<string, string>; state: ReplyWorkspaceState; setState: Dispatch<SetStateAction<ReplyWorkspaceState>>;
  conversation: Conversation; product: ReplyProduct; conversations: Conversation[];
  onSelectConversation: (id: string) => void; onUseReply: (version: ReplyVersion) => void;
  onSampleMessage: () => void; onBack: () => void; notify: (message: string) => void;
}) {
  const [pending, setPending] = useState<Pending | null>(null);
  const [knowledgeEdit, setKnowledgeEdit] = useState<{ id: string; body: string; enabled: boolean } | null>(null);
  const [knowledgeError, setKnowledgeError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [feedbackAttempt, setFeedbackAttempt] = useState(0);
  const [actionError, setActionError] = useState('');
  const [focusEditor, setFocusEditor] = useState(0);
  const [focusVersion, setFocusVersion] = useState(0);
  const errorSummary = useRef<HTMLDivElement>(null), feedbackSummary = useRef<HTMLDivElement>(null), editor = useRef<HTMLTextAreaElement>(null), versionHeading = useRef<HTMLHeadingElement>(null);
  const context = replyContext(conversation, product, reviewVersions);
  const draft = state.drafts[conversation.id] || emptyReplyDraft();
  const knowledge = state.knowledge.find(item => item.id === draft.knowledgeId);
  const inputKey = replyInputKey(context, draft, knowledge);
  const sourceCurrent = !!draft.sourceKey && draft.sourceKey === inputKey;
  const issues = checkReply(context, draft, knowledge);
  if (!draft.acknowledged) issues.push({ field: 'review', message: '保存前请核对最新消息、引用内容及回复文字。' });
  const versions = state.versions.filter(item => item.context.conversationId === conversation.id);
  const selected = versions.find(item => item.id === state.selectedVersionId) || versions.at(-1);
  const feedbackMap = latestReplyFeedback(state.feedback), latestFeedback = selected ? feedbackMap.get(selected.id) : undefined;
  const feedbackInput = selected ? state.feedbackDrafts[selected.id] || (latestFeedback ? { quality: latestFeedback.quality, relevance: latestFeedback.relevance, comment: latestFeedback.comment } : freshFeedback()) : freshFeedback();
  const setFeedbackInput = (change: FeedbackInput | ((current: FeedbackInput) => FeedbackInput)) => {
    if (!selected) return;
    setState(current => ({ ...current, feedbackDrafts: { ...current.feedbackDrafts, [selected.id]: typeof change === 'function' ? change(current.feedbackDrafts[selected.id] || feedbackInput) : change } }));
  };
  const feedbackDirty = JSON.stringify({ ...feedbackInput, comment: feedbackInput.comment.trim() }) !== JSON.stringify(latestFeedback ? { quality: latestFeedback.quality, relevance: latestFeedback.relevance, comment: latestFeedback.comment } : freshFeedback());
  const feedbackErrors = validateReplyFeedback(feedbackInput);
  const metrics = replyFeedbackSummary(versions, state.feedback);
  const media = mediaReadiness(draft.settings);
  const edit = (patch: Partial<ReplyDraft>) => { setState(current => ({ ...current, drafts: { ...current.drafts, [conversation.id]: { ...(current.drafts[conversation.id] || emptyReplyDraft()), ...patch, acknowledged: patch.acknowledged ?? false } } })); setActionError(''); };
  const settings = (patch: Partial<ReplySettings>) => edit({ settings: { ...draft.settings, ...patch } });
  useEffect(() => {
    setAttempt(0); setActionError('');
    setState(current => current.drafts[conversation.id]?.acknowledged ? { ...current, drafts: { ...current.drafts, [conversation.id]: { ...current.drafts[conversation.id], acknowledged: false } } } : current);
  }, [inputKey]);
  useEffect(() => { setPending(null); setKnowledgeEdit(null); }, [conversation.id]);
  useEffect(() => { setFeedbackAttempt(0); }, [selected?.id]);
  useEffect(() => { if (attempt) errorSummary.current?.focus(); }, [attempt]);
  useEffect(() => { if (feedbackAttempt && feedbackErrors.length) feedbackSummary.current?.focus(); }, [feedbackAttempt]);
  useEffect(() => { if (focusEditor) editor.current?.focus(); }, [focusEditor]);
  useEffect(() => { if (focusVersion) { versionHeading.current?.focus({ preventScroll: true }); versionHeading.current?.scrollIntoView({ block: 'start' }); } }, [focusVersion]);

  const perform = (action: Pending) => {
    setPending(null); setActionError('');
    if (action.kind === 'generate') {
      const next = generateDemoReply(context, draft, knowledge);
      if (next.error) { setActionError(next.error); return; }
      edit(next.draft); setAttempt(0); setFocusEditor(value => value + 1); notify('已按样例规则起草；请核对事实、语气与引用内容。');
      return;
    }
    const version = state.versions.find(item => item.id === action.id); if (!version) return;
    if (action.kind === 'load') { edit(loadReplyVersion(version)); setState(current => ({ ...current, selectedVersionId: version.id })); setFocusEditor(value => value + 1); }
    if (action.kind === 'select') setState(current => ({ ...current, selectedVersionId: version.id }));
    if (action.kind === 'use') onUseReply(version);
  };
  const act = (action: Pending) => {
    if (action.kind === 'select' && action.id === selected?.id) return;
    if ((action.kind === 'generate' || action.kind === 'load') && replyDirty(draft) || action.kind === 'use' && !!conversation.draft.trim() && conversation.draft !== selected?.text) setPending(action);
    else perform(action);
  };
  const save = () => {
    const next = saveReplyVersion(state, context, draft, crypto.randomUUID(), new Date().toISOString());
    if (!next.version) { setActionError(next.issues.map(item => item.message).join(' ')); setAttempt(value => value + 1); return; }
    setState(next.state); setAttempt(0); setActionError(''); setFocusVersion(value => value + 1); notify(`已保存回复版本${next.version.number}，没有发送消息。`);
  };
  const saveFeedback = () => {
    setFeedbackAttempt(value => value + 1);
    if (!selected || feedbackErrors.length) return;
    if (state.feedback.length >= 50) { notify('本地预览最多保存50次评审记录，刷新会清空。'); return; }
    if (!feedbackDirty) { notify('当前评审已保存，没有重复新增记录。'); return; }
    const record: ReplyFeedback = { id: crypto.randomUUID(), versionId: selected.id, revision: (latestFeedback?.revision || 0) + 1, quality: feedbackInput.quality, relevance: feedbackInput.relevance, comment: feedbackInput.comment.trim(), source: 'operator_review', savedAt: new Date().toISOString() };
    setState(current => ({ ...current, feedback: [...current.feedback, record] })); setFeedbackInput({ ...feedbackInput, comment: record.comment }); setFeedbackAttempt(0); notify('运营评审已保存，指标按该回复版本的最新记录计算。');
  };
  const addImprovement = () => {
    if (!selected || !latestFeedback || latestFeedback.quality !== 'negative' && latestFeedback.relevance !== 'negative') return;
    if (state.improvements.some(item => item.versionId === selected.id)) { notify('此回复版本已在改进清单中，原评审依据保留。'); return; }
    setState(current => ({ ...current, improvements: [...current.improvements, { id: crypto.randomUUID(), versionId: selected.id, feedbackId: latestFeedback.id, reason: latestFeedback.comment, createdAt: new Date().toISOString() }] })); notify('已加入本地改进清单，尚未修改知识或模型。');
  };
  const selectedCurrent = selected && selected.sourceKey === replyInputKey(context, selected, state.knowledge.find(item => item.id === selected.knowledge.id));
  const ratingField = (key: 'quality' | 'relevance', label: string) => <label className="form-field">{label}<select id={`feedback-${key}`} value={feedbackInput[key]} onChange={event => setFeedbackInput(current => ({ ...current, [key]: event.target.value as Rating }))}>{Object.entries(ratingNames).map(([value, name]) => <option value={value} key={value}>{name}</option>)}</select></label>;

  return <>
    <PageHeader title="应答与回复评估" description="围绕一份回复核对依据、表达方式与改进记录。" action={<>
        <a className="button secondary" href="#/support/replies?run=evaluate">打开持久反馈评估</a>
        <button className="button secondary" onClick={onBack}><ArrowLeft size={16} />返回会话</button>
      </>} />
    <div className="reply-workspace-toolbar"><label className="form-field">当前演示会话<select value={conversation.id} onChange={event => onSelectConversation(event.target.value)}>{conversations.map(item => <option value={item.id} key={item.id}>{item.name} / {item.subject}</option>)}</select></label><div className="reply-workspace-tabs">{([['compose', '回复准备'], ['evaluation', '质量反馈']] as const).map(([value, label]) => <button key={value} aria-pressed={state.view === value} onClick={() => setState(current => ({ ...current, view: value }))}>{label}</button>)}</div><Status tone="attention">尚未发送</Status></div>
    {state.view === 'compose' ? <div className="reply-preparation-layout">
      <aside className="reply-evidence" aria-label="回复依据"><h2><BookOpen size={18} />核对依据</h2><section><h3>最新消息</h3><blockquote>{context.messages.at(-1)?.text || '暂无消息'}</blockquote><p>{context.messages.at(-1)?.id} / 虚构顾客{context.customerName}</p><details><summary>查看完整消息与样例切换</summary>{context.messages.map(message => <p key={message.id}><strong>{message.from === 'customer' ? context.customerName : '坐席'}</strong> {message.text}</p>)}<button className="button quiet" onClick={onSampleMessage}>载入下一条虚构消息</button><small>用于核对新消息到来后旧回复如何失效。</small></details></section><section><h3>商品快照</h3><strong>{product.english}</strong><p>{product.sku}</p><dl><div><dt>商品层库存</dt><dd>{product.stock === null ? '未知' : product.stock}</dd></div><div><dt>具体颜色/尺码</dt><dd>尚未核验</dd></div><div><dt>送达/补货日期</dt><dd>尚未核验</dd></div></dl></section>{draft.observation && <section className="reply-observation"><h3>人工核对来源 / v{draft.observation.number}</h3><Status tone={draft.observation.sourceContextKey === replyContextKey(context) ? 'neutral' : 'attention'}>{draft.observation.sourceContextKey === replyContextKey(context) ? '当前核对依据' : '核对依据已变化'}</Status><p>{draft.observation.messageId} / {draft.observation.ruleVersion} / 模型未连接</p><p>{draft.observation.intent}；{draft.observation.emotion}</p><blockquote>{draft.observation.conditions}</blockquote><p>待核实：{draft.observation.questions || '人工未保留问题'}</p><button className="text-button" onClick={() => edit({ observation: undefined, settings: { ...draft.settings, emotion: 'unknown' }, sourceKey: null, acknowledged: false })}>清除此核对依据</button><small>清除后文字保留、顾虑场景重置，需重新起草。</small></section>}<section><label className="form-field">知识依据<select id="reply-knowledge" value={draft.knowledgeId} onChange={event => edit({ knowledgeId: event.target.value })}>{state.knowledge.map(item => <option value={item.id} key={item.id}>{item.title} / v{item.revision}{item.enabled ? '' : ' / 未启用'}</option>)}</select></label>{knowledge && <><Status tone={knowledge.enabled ? 'neutral' : 'attention'}>{knowledge.id} / 版本{knowledge.revision}</Status><p className="reply-knowledge-body">{knowledge.body}</p><button className="text-button" onClick={() => { setKnowledgeEdit({ id: knowledge.id, body: knowledge.body, enabled: knowledge.enabled }); setKnowledgeError(''); }}><Pencil size={14} />编辑演示知识</button></>}<p>人工编写样例，仅供本地演示；不是已批准售后规则。</p></section></aside>
      <section className="reply-editor-panel" aria-label="回复编辑"><div className="section-heading"><h2>回复编辑</h2><Status tone={draft.text && !sourceCurrent ? 'attention' : 'neutral'}>{!draft.text ? '尚未起草' : sourceCurrent ? '依据未变化' : '依据已变化'}</Status></div><p className="reply-demo-note">按样例规则拼接文字，未调用语言模型。偏好与情绪由人选择，未识别真实画像。</p>
        {attempt > 0 && (issues.length > 0 || actionError) && <div className="error-summary" role="alert" tabIndex={-1} ref={errorSummary}><h3>请先核对回复</h3>{issues.map((issue, index) => <button key={index} onClick={() => document.getElementById(`reply-${issue.field}`)?.focus()}>{issue.message}</button>)}{actionError && !issues.length && <p>{actionError}</p>}</div>}
        <div className="reply-preference-fields"><label className="form-field">语气<select value={draft.settings.tone} onChange={event => settings({ tone: event.target.value as ReplySettings['tone'] })}><option value="clear">清晰直接</option><option value="warm">温和亲切</option></select></label><label className="form-field">表达偏好（演示）<select value={draft.settings.detail} onChange={event => settings({ detail: event.target.value as ReplySettings['detail'] })}><option value="brief">简短文字</option><option value="steps">分步说明</option></select></label><label className="form-field">情绪场景（人工输入）<select value={draft.settings.emotion} onChange={event => settings({ emotion: event.target.value as ReplySettings['emotion'] })}><option value="unknown">尚未确认</option><option value="concerned">需要耐心解释</option></select></label><label className="reply-check-field"><input type="checkbox" checked={draft.settings.emoji} onChange={event => settings({ emoji: event.target.checked })} /><span>允许表情{draft.settings.emotion === 'concerned' && <small>当前耐心解释场景保持克制，不添加表情</small>}</span></label></div>
        <div className="reply-generate-row"><button className="button secondary" disabled={conversation.ownership !== 'assistant'} onClick={() => act({ kind: 'generate' })}><Pencil size={16} />按样例规则起草</button><span>{conversation.ownership !== 'assistant' ? '人工流程已启动，自动起草保持停止。' : '保留来源版本，修改文字后再核对。'}</span></div>
        <label className="form-field reply-text-field">回复文字<textarea id="reply-text" aria-label="回复文字" aria-describedby="reply-length" ref={editor} value={draft.text} onChange={event => edit({ text: event.target.value })} placeholder="先核对左侧依据，再起草或修改回复。" aria-invalid={attempt > 0 && (!draft.text.trim() || draft.text.length > 4000)} /><small id="reply-length">{draft.text.length}/4000字符 / 英文虚构会话</small></label>
        {draft.text && !sourceCurrent && <p className="inline-notice">消息、商品、设置或知识已变化。当前文字保留，重新起草后再核对保存。</p>}
        <div className="reply-media-fields"><label className="form-field">回复形式<select id="reply-format" value={draft.settings.format} onChange={event => settings({ format: event.target.value as ReplySettings['format'], fallbackFrom: null })}><option value="text">文字</option><option value="image">文字与示意图</option><option value="audio">语音</option></select></label><label className="form-field">本地能力场景<select value={draft.settings.capability} onChange={event => settings({ capability: event.target.value as ReplySettings['capability'] })}><option value="unverified">能力待核验</option><option value="text_only">仅文字场景</option><option value="text_image">文字与示意图场景</option></select></label></div><div className={`reply-media-status ${media.ready ? '' : 'needs-attention'}`}><p>{media.message}</p>{!media.ready && <button className="button secondary" onClick={() => edit(fallbackReplyToText(context, draft, knowledge))}>明确改为文字回复</button>}{draft.settings.fallbackFrom && <small>已明确从{draft.settings.fallbackFrom === 'image' ? '示意图' : '语音'}回退为文字，原文字保留。</small>}</div>
        {draft.settings.format === 'image' && media.ready && <figure className="reply-illustration"><svg viewBox="0 0 360 120" role="img" aria-label="规格核对示意图：先确认颜色和尺码，再检查库存"><rect x="12" y="20" width="130" height="76" rx="6" fill="#E6EEEA" stroke="#52676B" /><path d="M30 42h92M30 59h67M30 77h42M160 58h35m-10-10 10 10-10 10" fill="none" stroke="#163F46" strokeWidth="3" /><rect x="216" y="20" width="130" height="76" rx="6" fill="white" stroke="#52676B" /><path d="m237 56 12 12 23-28M286 44h38M286 62h27M237 82h87" fill="none" stroke="#163F46" strokeWidth="3" /></svg><figcaption>内置规格核对示意图；非商品实拍，不提供商品尺寸或颜色事实。</figcaption></figure>}
        <label className="reply-check-field reply-review-check"><input id="reply-review" type="checkbox" checked={draft.acknowledged} onChange={event => edit({ acknowledged: event.target.checked })} /><span>已核对最新消息、引用内容及回复文字<small>格式和来源检查不会判断文字语义是否正确。</small></span></label><div className="reply-save-row"><button className="button primary" onClick={save}><Save size={16} />保存核对版本</button><span>当前会话内保存，刷新会清空。</span></div>{actionError && !attempt && <p role="alert" className="field-error">{actionError}</p>}
      </section>
      <aside className="reply-version-panel" aria-label="回复版本"><h2 ref={versionHeading} tabIndex={-1}><History size={18} />已保存回复</h2>{versions.length ? <><div className="reply-version-list">{[...versions].reverse().map(version => <button key={version.id} aria-pressed={selected?.id === version.id} onClick={() => act({ kind: 'select', id: version.id })}><strong>版本{version.number}</strong><span>{version.settings.format === 'text' ? '文字' : version.settings.format === 'image' ? '文字与示意图' : '语音'} / 知识v{version.knowledge.revision}</span><small>{feedbackMap.has(version.id) ? '已有运营评审' : '尚未评审'}</small></button>)}</div>{selected && <><Status tone={selectedCurrent ? 'neutral' : 'attention'}>{selectedCurrent ? '来源仍一致' : '历史依据 / 仅供参考'}</Status><p className="reply-saved-text">{selected.text}</p><button className="button secondary full-width" onClick={() => act({ kind: 'load', id: selected.id })}>载入编辑</button><button className="button primary full-width" disabled={!selectedCurrent || selected.settings.format !== 'text' || conversation.ownership !== 'assistant'} onClick={() => act({ kind: 'use', id: selected.id })}><MessageSquare size={15} />送回会话草稿</button><p className="reply-version-hint">仅当前依据的文字版本可送回草稿；没有发送、附件上传或送达回执。</p><button className="text-button" onClick={() => setState(current => ({ ...current, view: 'evaluation' }))}>评审这个版本<ArrowRight size={14} /></button><details><summary>查看固定知识与消息依据</summary><p>{selected.knowledge.id} / v{selected.knowledge.revision}</p><p>{selected.knowledge.body}</p><p>消息：{selected.context.messages.at(-1)?.id}</p></details></>}</> : <div className="reply-versions-empty"><FileText size={30} /><h3>核对后保存第一版</h3><p>版本固定消息、商品、知识、设置与文字，后续修改不改写旧回复。</p></div>}</aside>
    </div> : <div className="reply-evaluation"><section className="reply-evaluation-summary"><h2>当前会话的评审记录</h2><dl><div><dt>已保存回复</dt><dd>{metrics.savedVersions}版</dd></div><div><dt>已评审版本</dt><dd>{metrics.reviewedVersions}版</dd></div><div><dt>质量符合</dt><dd>{metrics.quality.rate === null ? '暂无已评样本' : `${metrics.quality.positive}/${metrics.quality.rated}个已评版本`}</dd></div><div><dt>相关性符合</dt><dd>{metrics.relevance.rate === null ? '暂无已评样本' : `${metrics.relevance.positive}/${metrics.relevance.rated}个已评版本`}</dd></div><div><dt>消费者满意度</dt><dd>暂无消费者反馈 / 0个样本</dd></div></dl><p>每个版本只取最新一次运营评审。未评审维度不进入分母；运营评审不是消费者满意度，也不会自动修改模型。</p></section>
      {!selected ? <div className="reply-evaluation-empty"><h2>先保存一份可回看的回复</h2><p>评审始终关联固定版本，不能给仍在变化的文字计分。</p><button className="button secondary" onClick={() => setState(current => ({ ...current, view: 'compose' }))}>回到回复准备</button></div> : <div className="reply-evaluation-layout"><section className="reply-assessed-version"><label className="form-field">评审回复版本<select value={selected.id} onChange={event => act({ kind: 'select', id: event.target.value })}>{versions.map(version => <option key={version.id} value={version.id}>版本{version.number} / 知识v{version.knowledge.revision}</option>)}</select></label><h2>版本{selected.number}的固定文字</h2><p className="reply-saved-text">{selected.text}</p><details><summary>核对引用知识</summary><p>{selected.knowledge.body}</p><p>知识v{selected.knowledge.revision} / 消息{selected.context.messages.at(-1)?.id}</p></details><Status>尚未发送</Status></section><section className="reply-feedback-form" aria-label="运营质量评审"><div className="section-heading"><h2>运营人员评审</h2><Status>{feedbackDirty ? '有未保存评审' : latestFeedback ? `已保存第${latestFeedback.revision}次评审` : '尚未评审'}</Status></div>{feedbackAttempt > 0 && feedbackErrors.length > 0 && <div className="error-summary" role="alert" tabIndex={-1} ref={feedbackSummary}><h3>请补齐评审</h3>{feedbackErrors.map((issue, index) => <button key={index} onClick={() => document.getElementById(`feedback-${issue.field}`)?.focus()}>{issue.message}</button>)}</div>}<div className="reply-feedback-fields">{ratingField('quality', '回复质量')}{ratingField('relevance', '与问题相关性')}</div><label className="form-field">评审说明<textarea id="feedback-comment" aria-label="评审说明" aria-describedby={feedbackAttempt > 0 && feedbackErrors.some(item => item.field === 'comment') ? 'feedback-comment-error' : undefined} aria-invalid={feedbackAttempt > 0 && feedbackErrors.some(item => item.field === 'comment')} value={feedbackInput.comment} onChange={event => setFeedbackInput(current => ({ ...current, comment: event.target.value }))} placeholder="需要改进时，说明哪一句和依据不一致。" />{feedbackAttempt > 0 && feedbackErrors.some(item => item.field === 'comment') && <small className="field-error" id="feedback-comment-error">{feedbackErrors.find(item => item.field === 'comment')?.message}</small>}</label><button className="button primary" onClick={saveFeedback}><CheckCheck size={16} />保存运营评审</button>{latestFeedback && <div className="reply-last-feedback"><h3>已保存的评审</h3><p>质量：{ratingNames[latestFeedback.quality]} / 相关性：{ratingNames[latestFeedback.relevance]}</p><p>{latestFeedback.comment || '没有附加说明'}</p>{(latestFeedback.quality === 'negative' || latestFeedback.relevance === 'negative') && <button className="button secondary" onClick={addImprovement}><ClipboardList size={16} />加入改进清单</button>}<small>重复评审保留修订记录，汇总只计最新一次。</small></div>}</section></div>}
      <section className="reply-improvement-list"><h2>改进清单</h2>{state.improvements.filter(item => versions.some(version => version.id === item.versionId)).length ? state.improvements.filter(item => versions.some(version => version.id === item.versionId)).map(item => <article key={item.id}><div><strong>回复版本{versions.find(version => version.id === item.versionId)?.number}</strong><Status tone="attention">待改进</Status></div><p>{item.reason}</p><small>依据评审{state.feedback.find(feedback => feedback.id === item.feedbackId)?.revision} / 尚未修改知识或验证改进效果</small></article>) : <p>需要改进的已保存评审可加入此处，保留原回复及原因。</p>}</section>
    </div>}
    {pending && <Modal title={pending.kind === 'use' ? '替换会话中的草稿' : '替换未保存的回复'} onClose={() => setPending(null)}><div className="modal-body"><p>{pending.kind === 'use' ? '会话已有草稿。确认后替换文字，原草稿保留为历史参考；不会发送消息。' : '当前回复有未保存修改。继续会替换编辑区文字与对应设置，已保存版本保留。'}</p>{pending.kind === 'use' && <><h3>当前会话草稿</h3><p className="reply-replacement-text">{conversation.draft}</p><h3>准备送回的文字</h3><p className="reply-replacement-text">{state.versions.find(item => item.id === pending.id)?.text}</p></>}</div><footer className="modal-footer"><button className="button secondary" onClick={() => setPending(null)}>继续编辑当前内容</button><button className="button primary" onClick={() => perform(pending)}>{pending.kind === 'use' ? '确认替换草稿' : '确认继续'}</button></footer></Modal>}
    {knowledgeEdit && <Modal title="编辑演示知识" onClose={() => setKnowledgeEdit(null)}><div className="modal-body"><p>另存知识新版本，已保存回复仍引用原文。当前草稿需要重新起草并核对；此操作不发布到客服渠道。</p><label className="form-field">知识原文<textarea value={knowledgeEdit.body} onChange={event => setKnowledgeEdit(current => current && ({ ...current, body: event.target.value }))} /></label><label className="reply-check-field"><input type="checkbox" checked={knowledgeEdit.enabled} onChange={event => setKnowledgeEdit(current => current && ({ ...current, enabled: event.target.checked }))} /><span>在本地演示起草中启用</span></label>{knowledgeError && <p className="field-error" role="alert">{knowledgeError}</p>}</div><footer className="modal-footer"><button className="button secondary" onClick={() => setKnowledgeEdit(null)}>取消编辑</button><button className="button primary" onClick={() => { if (!knowledgeEdit.body.trim() || knowledgeEdit.body.length > 2000) { setKnowledgeError('知识原文需为1至2000字符。'); return; } setState(current => ({ ...current, knowledge: current.knowledge.map(item => item.id === knowledgeEdit.id ? { ...item, body: knowledgeEdit.body.trim(), enabled: knowledgeEdit.enabled, revision: item.revision + 1 } : item) })); setKnowledgeEdit(null); notify('演示知识已另存新版本，原回复依据保留。'); }}>另存知识新版本</button></footer></Modal>}
  </>;
}
