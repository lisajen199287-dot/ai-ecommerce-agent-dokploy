import { useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { AlertCircle, Check, FileText, History, LocateFixed, Save, ShieldCheck } from 'lucide-react';
import { Modal, PageHeader, ProductMark, Status } from '../components/Shared';
import { products } from '../fixtures';
import { copyContextKey, copyFingerprint, dictionaryVersion, getDemoCopy, reviewCopy, type CopyContext, type CopyState, type CopyVersion } from '../copy-model';
import type { CreativeCopy } from '../creative-model';

const styleNames = { clear: '清晰说明', short: '社媒简短', detail: '细节导向' };
const languageNames = { en: '英文', zh: '中文' };
type Replacement = { kind: 'demo' } | { kind: 'version'; version: CopyVersion };

export function CopywritingStudio({ state, setState, notify, onUseInCreative }: {
  state: CopyState; setState: Dispatch<SetStateAction<CopyState>>; notify: (text: string) => void; onUseInCreative: (copy: CreativeCopy) => void;
}) {
  const product = products.find(item => item.id === state.context.productId)!;
  const [replacement, setReplacement] = useState<Replacement | null>(null);
  const [comparing, setComparing] = useState<CopyVersion | null>(null);
  const [showModelInfo, setShowModelInfo] = useState(false);
  const [attempted, setAttempted] = useState(false);
  const headlineRef = useRef<HTMLInputElement>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);
  const contextChanged = copyContextKey(state.context) !== copyContextKey(state.sourceContext);
  const hasText = !!(state.headline.trim() || state.body.trim());
  const hasUnsaved = hasText && copyFingerprint(state) !== state.lastSavedFingerprint;
  const reviewCurrent = state.review?.fingerprint === copyFingerprint(state);
  const errors = { headline: !state.headline.trim(), body: !state.body.trim() };
  const sourceProduct = products.find(item => item.id === state.sourceContext.productId)!;
  const changeContext = (patch: Partial<CopyContext>) => setState(current => ({ ...current, context: { ...current.context, ...patch } }));
  const applyReplacement = (action: Replacement) => {
    if (action.kind === 'demo') {
      const content = getDemoCopy(state.context, state.context.language === 'en' ? product.english : product.name);
      setState(current => ({ ...current, ...content, sourceContext: structuredClone(content.context), review: null }));
      notify('已载入人工编写的演示文案，未调用模型。');
    } else {
      const version = action.version;
      setState(current => ({ ...current, ...structuredClone(version.content), sourceContext: structuredClone(version.content.context), review: structuredClone(version.review), lastSavedFingerprint: copyFingerprint(version.content) }));
      notify(`已载入文案版本${version.version}。`);
    }
    setReplacement(null); setComparing(null); setAttempted(false);
  };
  const requestReplacement = (action: Replacement) => hasUnsaved ? setReplacement(action) : applyReplacement(action);
  const check = () => {
    setAttempted(true);
    if (errors.headline || errors.body) { (errors.headline ? headlineRef.current : bodyRef.current)?.focus(); return; }
    if (contextChanged) { notify('先核对当前商品、语言与文案来源，再检查。'); return; }
    const review = reviewCopy(state); setState(current => ({ ...current, review }));
    notify(review.issues.length ? `演示检查发现${review.issues.length}处待复核内容。` : '演示词库无命中；商品事实与平台要求仍需复核。');
  };
  const save = () => {
    setAttempted(true);
    if (errors.headline || errors.body) { (errors.headline ? headlineRef.current : bodyRef.current)?.focus(); return; }
    if (contextChanged) { notify('先核对文案来源，再保存当前版本。'); return; }
    if (state.versions.some(version => copyFingerprint(version.content) === copyFingerprint(state))) {
      setState(current => ({ ...current, lastSavedFingerprint: copyFingerprint(current) }));
      notify('当前文案已有保存版本。'); return;
    }
    setState(current => ({ ...current, lastSavedFingerprint: copyFingerprint(current), versions: [...current.versions, {
      version: current.versions.length + 1,
      content: { context: structuredClone(current.context), headline: current.headline, body: current.body },
      review: current.review?.fingerprint === copyFingerprint(current) ? structuredClone(current.review) : null,
    }] }));
    notify('文案版本已保存在本地预览，未发布到任何渠道。');
  };

  return <>
    <PageHeader title="卖点与文案" eyebrow="广告投放 / 内容准备" description="依据、编辑和复核留在一处，版本变化可回看。"
      action={<><button className="button secondary" disabled={contextChanged || !state.headline.trim() || !state.body.trim()} onClick={() => onUseInCreative({ productId: state.context.productId, headline: state.headline, body: state.body, version: state.versions.find(item => copyFingerprint(item.content) === copyFingerprint(state))?.version || null, review: reviewCurrent ? state.review!.issues.length ? '演示词库有待复核项' : '演示词库无命中，仍需人工复核' : '尚未完成当前演示检查' })}>用于创意画布</button><button className="button primary" onClick={save}><Save size={16} />保存文案版本</button></>} />
    <div className="copy-layout">
      <aside className="copy-source" aria-label="商品与卖点依据">
        <h2>商品与依据</h2>
        <label className="form-field">当前商品<select value={state.context.productId} onChange={event => changeContext({ productId: event.target.value })}>{products.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <ProductMark product={product} large />
        <h3>{product.name}</h3><p className="source-sku">{product.sku}</p>
        <div className="source-fact"><Status tone="success">演示商品详情</Status><p>{product.description}</p><small>来源：独立虚构商品样本 v1</small></div>
        <div className="source-fact fact-gap"><Status tone="attention">仍需核验</Status><p>{product.id === 'trail-pack' ? '颜色、材质报告和防水等级' : product.id === 'camp-table' ? '尺寸、承重及供应商报告' : product.id === 'camp-lamp' ? '电池、运输条件、认证和库存' : '尺寸、材质及物流成本'}</p></div>
        <p className="source-boundary"><ShieldCheck size={15} />待核验资料不能被写成已确认卖点。</p>
      </aside>
      <section className="copy-editor" aria-label="文案编辑器">
        <div className="copy-editor-heading"><h2>当前文案</h2><Status tone={hasUnsaved ? 'attention' : 'neutral'}>{hasUnsaved ? '有未保存修改' : hasText ? '已保存版本内容' : '尚未填写'}</Status></div>
        <div className="copy-options"><label className="form-field">语言<select value={state.context.language} onChange={event => changeContext({ language: event.target.value as CopyContext['language'] })}><option value="en">英文</option><option value="zh">中文</option></select></label><label className="form-field">表达风格<select value={state.context.style} onChange={event => changeContext({ style: event.target.value as CopyContext['style'] })}>{Object.entries(styleNames).map(([key, name]) => <option key={key} value={key}>{name}</option>)}</select></label></div>
        {contextChanged && <div className="inline-notice copy-context-changed"><AlertCircle size={17} /><div><p>配置已改变，现有文案仍来自{sourceProduct.name} / {languageNames[state.sourceContext.language]} / {styleNames[state.sourceContext.style]}。</p><button className="text-button" onClick={() => setState(current => ({ ...current, sourceContext: structuredClone(current.context), review: null }))}>保留文字，确认使用当前依据</button></div></div>}
        <label className="form-field copy-headline">标题<input ref={headlineRef} value={state.headline} maxLength={160} onChange={event => setState(current => ({ ...current, headline: event.target.value }))} placeholder="输入需要审核的商品标题" aria-invalid={attempted && errors.headline} aria-describedby={attempted && errors.headline ? 'copy-headline-error' : undefined} />{attempted && errors.headline && <small className="field-error" id="copy-headline-error">填写标题，便于识别这个版本。</small>}</label>
        <label className="form-field copy-body">正文<textarea ref={bodyRef} value={state.body} maxLength={5000} onChange={event => setState(current => ({ ...current, body: event.target.value }))} placeholder="围绕已经确认的卖点编辑内容" aria-invalid={attempted && errors.body} aria-describedby={attempted && errors.body ? 'copy-body-error' : undefined} />{attempted && errors.body && <small className="field-error" id="copy-body-error">填写正文后再检查或保存。</small>}</label>
        <div className="copy-editor-meta"><span>{state.body.length} / 5000字符</span><span>输入保留在当前预览</span></div>
        <div className="copy-editor-actions"><button className="button secondary" onClick={() => requestReplacement({ kind: 'demo' })}><FileText size={16} />载入演示文案</button><button className="button secondary" onClick={check}><ShieldCheck size={16} />检查文案</button></div>
        <div className="model-connection"><div><Status tone="attention">模型尚未接入</Status><p>可先手工编辑或载入演示稿。真实生成、任务重试和质量评测仍待接入。</p></div><button className="text-button" onClick={() => setShowModelInfo(true)}>接入要求</button></div>
      </section>
      <aside className="copy-review" aria-label="文案检查与版本">
        <div className="section-heading"><h2>检查结果</h2><Status tone={!reviewCurrent && state.review ? 'attention' : 'neutral'}>{state.review ? reviewCurrent ? '本次演示检查' : '结果已过期' : '尚未检查'}</Status></div>
        {!reviewCurrent && state.review && <div className="inline-notice"><AlertCircle size={16} /><p>文案或配置已改变，以下是旧检查结果。请重新检查。</p></div>}
        {state.review ? state.review.issues.length ? <div className="copy-issues">{state.review.issues.map((issue, index) => <button key={`${issue.field}-${issue.start}-${index}`} disabled={!reviewCurrent} onClick={() => {
          const field = issue.field === 'headline' ? headlineRef.current : bodyRef.current;
          field?.focus(); field?.setSelectionRange(issue.start, issue.end);
        }}><span className="issue-term"><strong>{issue.word}</strong><LocateFixed size={15} /></span><p>{issue.reason}</p><small>{issue.field === 'headline' ? '标题' : '正文'} / 第{issue.start + 1}–{issue.end}字符</small></button>)}</div> : <div className="copy-no-issues"><Check size={22} /><h3>演示词库无命中</h3><p>不代表广告平台或法律审核通过，商品事实仍需人工核验。</p></div> : <div className="copy-unchecked"><ShieldCheck size={24} /><p>编辑后检查，可定位到待复核的词句。</p></div>}
        <p className="dictionary-note">词库：{dictionaryVersion}<br />独立演示规则，不替代平台政策。</p>
        <section className="copy-versions"><h3><History size={16} />保存版本</h3>{state.versions.length ? [...state.versions].reverse().map(version => <button key={version.version} onClick={() => setComparing(version)}><span><strong>版本{version.version}</strong><small>{version.content.headline}</small></span><span>对比</span></button>) : <p>保存后可对比变化，也可重新载入。</p>}</section>
      </aside>
    </div>
    {replacement && <Modal title={replacement.kind === 'demo' ? '载入演示文案' : `载入版本${replacement.version.version}`} onClose={() => setReplacement(null)}><div className="modal-body"><p>当前文案有未保存修改。继续将替换当前标题、正文和来源配置，已保存版本会保留。</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setReplacement(null)}>继续编辑当前文案</button><button className="button primary" onClick={() => applyReplacement(replacement)}>确认载入</button></footer></Modal>}
    {comparing && <Modal title={`当前文案与版本${comparing.version}对比`} wide onClose={() => setComparing(null)}><div className="version-comparison"><section><h3>已保存 / 版本{comparing.version}</h3><small>{languageNames[comparing.content.context.language]} / {styleNames[comparing.content.context.style]}</small><h4>{comparing.content.headline}</h4><p>{comparing.content.body}</p></section><section><h3>当前编辑</h3><small>{languageNames[state.context.language]} / {styleNames[state.context.style]}</small><h4>{state.headline || '尚未填写标题'}</h4><p>{state.body || '尚未填写正文'}</p></section></div><footer className="modal-footer"><button className="button secondary" onClick={() => setComparing(null)}>返回编辑</button><button className="button primary" onClick={() => { const version = comparing; setComparing(null); requestReplacement({ kind: 'version', version }); }}>载入这个版本</button></footer></Modal>}
    {showModelInfo && <Modal title="文案生成接入要求" onClose={() => setShowModelInfo(false)}><div className="modal-body"><p>需要确认模型服务、费用上限、可发送的数据范围，以及生成失败、质量反馈和内容审核规则。商品和客户资料的处理范围确认后再连接真实服务。</p><div className="inline-notice"><AlertCircle size={17} /><p>本页的演示文案由固定样本提供，没有调用任何模型或广告平台。</p></div></div><footer className="modal-footer"><button className="button primary" onClick={() => setShowModelInfo(false)}>返回编辑</button></footer></Modal>}
  </>;
}
