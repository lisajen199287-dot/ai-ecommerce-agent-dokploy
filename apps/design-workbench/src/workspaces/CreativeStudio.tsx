import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { AlertCircle, Download, History, ImagePlus, Save, Upload } from 'lucide-react';
import { Modal, PageHeader, Status } from '../components/Shared';
import { ExportDownloadPanel } from '../components/ExportDownloadPanel';
import { products } from '../fixtures';
import { creativeFingerprint, creativeFormats, parseCreativeTemplate, validateCreative, type CreativeDraft, type CreativeState, type CreativeTemplate, type CreativeVersion } from '../creative-model';
import { blobBase64, readLocalImage, renderCreative } from '../creative-renderer';
import type { ExportInput } from '../design-export';

type Rendered = Awaited<ReturnType<typeof renderCreative>> & { fingerprint: string; url: string };
type Replacement = { kind: 'copy' } | { kind: 'version'; value: CreativeVersion };

export function CreativeStudio({ state, setState, notify }: {
  state: CreativeState; setState: Dispatch<SetStateAction<CreativeState>>; notify: (message: string) => void;
}) {
  const { draft } = state;
  const fingerprint = creativeFingerprint(draft);
  const errors = validateCreative(draft);
  const invalid = Object.keys(errors).length > 0;
  const saved = state.versions.find(item => item.fingerprint === fingerprint);
  const [rendered, setRendered] = useState<Rendered | null>(null);
  const [renderError, setRenderError] = useState('');
  const [renderAttempt, setRenderAttempt] = useState(0);
  const [fileError, setFileError] = useState('');
  const [reading, setReading] = useState(false);
  const [replacement, setReplacement] = useState<Replacement | null>(null);
  const [templateName, setTemplateName] = useState('');
  const [templateOpen, setTemplateOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportRequest, setExportRequest] = useState<ExportInput | null>(null);
  const [exportInfo, setExportInfo] = useState('');
  const imageInput = useRef<HTMLInputElement>(null);
  const templateInput = useRef<HTMLInputElement>(null);
  const imageRead = useRef(0);
  const edit = (patch: Partial<CreativeDraft>) => setState(current => ({ ...current, draft: { ...current.draft, ...patch } }));
  const currentRender = !!rendered && rendered.fingerprint === fingerprint && !invalid && !renderError;
  const canSave = currentRender && !rendered.warnings.length && !reading && !exporting;

  useEffect(() => {
    let active = true;
    setRenderError('');
    if (!invalid) renderCreative(draft).then(result => {
      if (!active) return;
      setRendered({ ...result, fingerprint, url: URL.createObjectURL(result.blob) });
    }, error => { if (active) setRenderError(error instanceof Error ? error.message : '预览未完成，请重试。'); });
    return () => { active = false; };
  }, [fingerprint, invalid, renderAttempt]);
  useEffect(() => () => { if (rendered) URL.revokeObjectURL(rendered.url); }, [rendered]);
  useEffect(() => () => { imageRead.current++; }, []);

  const loadImage = async (file: File | undefined) => {
    if (!file) return;
    const attempt = ++imageRead.current, productId = draft.productId;
    setReading(true); setFileError('');
    try {
      const image = await readLocalImage(file);
      if (attempt !== imageRead.current) return;
      setState(current => ({ ...current, draft: { ...current.draft, image: { ...image, productId } } }));
      notify('图片已读入本地预览，原图背景保留。');
    } catch (error) { if (attempt === imageRead.current) setFileError(error instanceof Error ? error.message : '图片未读入，请重试。'); }
    finally { if (attempt === imageRead.current) setReading(false); }
  };
  const applyTemplate = (template: CreativeTemplate) => edit({ templateId: template.id, layout: template.layout, background: template.background, textColor: template.textColor, accent: template.accent });
  const loadTemplate = async (file: File | undefined) => {
    if (!file) return;
    setFileError('');
    if (file.size > 65536) { setFileError('模板最多64KB，请检查JSON文件。'); return; }
    const parsed = parseCreativeTemplate(await file.text());
    if (!parsed.template) { setFileError(parsed.error!); return; }
    const template = { ...parsed.template, id: crypto.randomUUID() };
    setState(current => ({ ...current, templates: [...current.templates, template], draft: { ...current.draft, templateId: template.id, layout: template.layout, background: template.background, textColor: template.textColor, accent: template.accent } }));
    notify('模板已载入，图片和文案保留。');
  };
  const save = (): CreativeVersion | null => {
    if (!canSave) return null;
    if (saved) { notify(`当前内容已是版本${saved.version}。`); return saved; }
    if (state.versions.length >= 5) { notify('当前预览最多保留5个版本。请载入已有版本，或刷新前下载需要的内容。'); return null; }
    const version = { version: state.versions.length + 1, fingerprint, draft: structuredClone(draft) };
    setState(current => ({ ...current, versions: [...current.versions, version] }));
    notify(`创意版本${version.version}已保存在当前预览。`); return version;
  };
  const prepareExport = async () => {
    if (!canSave || !rendered) return;
    const snapshot = rendered, version = save(); if (!version) return;
    setExporting(true);
    try {
      const content = await blobBase64(snapshot.blob);
      setExportInfo(`版本${version.version} / ${snapshot.width}×${snapshot.height}px / ${products.find(item => item.id === version.draft.productId)!.name}`);
      setExportRequest({ kind: 'creative_preview', filename: `aiec-design-creative-v${version.version}.png`, content, width: snapshot.width, height: snapshot.height });
    } catch (error) { notify(error instanceof Error ? error.message : '文件编码失败，请重试。'); }
    finally { setExporting(false); }
  };
  const applyReplacement = (action: Replacement) => {
    if (action.kind === 'version') setState(current => ({ ...current, draft: structuredClone(action.value.draft) }));
    else if (state.pendingCopy) {
      const copy = state.pendingCopy;
      edit({ productId: copy.productId, headline: copy.headline, subline: copy.body, copySource: `${copy.version ? `文案版本${copy.version}` : '文案当前草稿'} / ${copy.review}` });
      setState(current => ({ ...current, pendingCopy: null }));
    }
    setReplacement(null);
  };
  const requestReplacement = (action: Replacement) => saved ? applyReplacement(action) : setReplacement(action);
  const fieldError = (name: string) => errors[name] && <small id={`creative-${name}-error`} className="field-error">{errors[name]}</small>;
  const fieldNames: Record<string, string> = { name: '画布名称', headline: '画布标题', subline: '画布说明', cta: '按钮文案', background: '画布底色', textColor: '文字颜色', accent: '强调颜色' };
  const fieldProps = (name: string) => ({ 'aria-label': fieldNames[name], 'aria-invalid': !!errors[name], 'aria-describedby': errors[name] ? `creative-${name}-error` : undefined });

  return <>
    <PageHeader title="创意素材" eyebrow="广告投放 / 内容准备" description="把图片、文案与版式放到同一张画布，核对后下载。" action={<><button className="button secondary" disabled={!canSave} onClick={save}><Save size={16} />保存创意版本</button><button className="button primary" disabled={!canSave} onClick={prepareExport}><Download size={16} />{exporting ? '正在准备PNG…' : '导出PNG预览'}</button></>} />
    {state.pendingCopy && <div className="inline-notice creative-incoming"><AlertCircle size={17} /><div><p>收到{products.find(item => item.id === state.pendingCopy!.productId)!.name}的文案，尚未替换当前画布。</p><button className="text-button" onClick={() => requestReplacement({ kind: 'copy' })}>载入这份文案</button></div><button className="text-button" onClick={() => setState(current => ({ ...current, pendingCopy: null }))}>忽略</button></div>}
    <div className="creative-layout">
      <aside className="creative-sources" aria-label="素材与模板">
        <h2>素材与模板</h2>
        <label className="form-field">关联商品<select value={draft.productId} onChange={event => edit({ productId: event.target.value })}>{products.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <section className="creative-image-source"><h3>主体图片</h3><strong>{draft.image ? draft.image.name : '商品演示线稿'}</strong><p>{draft.image ? `${draft.image.width}×${draft.image.height}px · 原图背景保留` : '项目内置透明线稿，非店铺实物照片。'}</p><input ref={imageInput} hidden type="file" tabIndex={-1} accept="image/png,image/jpeg,image/webp" aria-label="选择本机主体图片" onChange={event => { loadImage(event.target.files?.[0]); event.target.value = ''; }} /><button className="button secondary full-width" disabled={reading} onClick={() => imageInput.current?.click()}><ImagePlus size={16} />{reading ? '正在读取图片…' : '选择本机图片'}</button><small>PNG、JPEG、WebP，最多8MB。仅在本机预览中处理。</small>{draft.image && <button className="text-button" onClick={() => edit({ image: null })}>改用演示线稿</button>}</section>
        {errors.image && <div id="creative-image" tabIndex={-1} className="creative-image-warning" role="alert"><p>{errors.image}</p><button className="text-button" onClick={() => edit({ image: draft.image ? { ...draft.image, productId: draft.productId } : null })}>确认图片属于当前商品</button></div>}
        {fileError && <p className="field-error" role="alert">{fileError} 原素材和输入已保留。</p>}
        <div className="creative-service-note"><Status tone="attention">抠图服务未接入</Status><p>可使用已备好的透明图片，当前不会自动去除背景。</p></div>
        <section className="creative-templates"><h3>版式模板</h3><label className="form-field">选择模板<select value={draft.templateId} onChange={event => applyTemplate(state.templates.find(item => item.id === event.target.value)!)}>{state.templates.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><input hidden tabIndex={-1} ref={templateInput} type="file" accept="application/json,.json" aria-label="选择版式模板JSON" onChange={event => { loadTemplate(event.target.files?.[0]).catch(() => setFileError('模板文件读取失败，请重新选择。')); event.target.value = ''; }} /><button className="text-button" onClick={() => templateInput.current?.click()}><Upload size={15} />载入模板JSON</button><p>模板只包含名称、构图和配色。最多64KB，格式见工作台说明。</p></section>
      </aside>
      <section className="creative-canvas-section" aria-label="实际输出预览">
        <div className="creative-canvas-heading"><h2>画布预览</h2><Status tone={currentRender && !rendered.warnings.length ? 'success' : 'attention'}>{invalid ? '输入待修正' : renderError ? '预览未完成' : !currentRender ? '正在更新预览' : rendered.warnings.length ? '排版待调整' : '当前预览已就绪'}</Status></div>
        <div className="creative-canvas-mat">{currentRender ? <img className="creative-output-image" src={rendered.url} width={rendered.width} height={rendered.height} alt={`${draft.name}的实际PNG预览`} /> : <div className="creative-preview-placeholder"><ImagePlus size={28} /><p>{invalid ? '修正输入后显示当前画布' : renderError || '正在按当前输入生成画布…'}</p></div>}</div>
        <div className="creative-preview-caption"><strong>{creativeFormats[draft.format].width}×{creativeFormats[draft.format].height}px</strong><span>{draft.layout === 'center' ? '主体与说明' : '图文并列'} / {saved ? `已保存版本${saved.version}` : '当前草稿'}</span></div>
        <p className="creative-preview-note">预览与PNG导出使用同一次渲染。尺寸为设计样例，尚未验证平台要求。</p>
        {invalid && <div className="creative-validation" role="alert"><h3>请修正当前输入</h3><ul>{Object.entries(errors).map(([key, message]) => <li key={key}><a href={`#creative-${key}`} onClick={event => { event.preventDefault(); document.getElementById(`creative-${key}`)?.focus(); }}>{message}</a></li>)}</ul></div>}
        {currentRender && rendered.warnings.length > 0 && <div className="creative-validation" role="alert"><h3>预览有内容放不下，暂不能导出</h3><ul>{rendered.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul></div>}
        {renderError && <button className="text-button" onClick={() => setRenderAttempt(value => value + 1)}>重新生成预览</button>}
      </section>
      <aside className="creative-editor" aria-label="画布编辑与版本">
        <h2>编辑当前画布</h2>
        <label className="form-field">画布名称<input id="creative-name" value={draft.name} maxLength={80} onChange={event => edit({ name: event.target.value })} {...fieldProps('name')} />{fieldError('name')}</label>
        <div className="creative-format-controls"><label className="form-field">尺寸<select value={draft.format} onChange={event => edit({ format: event.target.value as CreativeDraft['format'] })}>{Object.entries(creativeFormats).map(([key, value]) => <option key={key} value={key}>{value.label} {value.width}×{value.height}</option>)}</select></label><label className="form-field">构图<select value={draft.layout} onChange={event => edit({ layout: event.target.value as CreativeDraft['layout'] })}><option value="center">主体与说明</option><option value="split">图文并列</option></select></label></div>
        <label className="form-field">品牌名称<input value={draft.brand} maxLength={40} onChange={event => edit({ brand: event.target.value })} /></label>
        <label className="form-field">画布标题<input id="creative-headline" value={draft.headline} maxLength={160} onChange={event => edit({ headline: event.target.value })} {...fieldProps('headline')} />{fieldError('headline')}</label>
        <label className="form-field">画布说明<textarea id="creative-subline" value={draft.subline} maxLength={5000} onChange={event => edit({ subline: event.target.value })} {...fieldProps('subline')} />{fieldError('subline')}</label>
        <label className="form-field">按钮文案<input id="creative-cta" value={draft.cta} maxLength={50} onChange={event => edit({ cta: event.target.value })} {...fieldProps('cta')} />{fieldError('cta')}</label>
        <div className="creative-color-fields">{([['background', '画布底色'], ['textColor', '文字颜色'], ['accent', '强调颜色']] as const).map(([key, label]) => <label className="form-field" key={key}>{label}<span className="creative-color-control"><span className="creative-color-swatch" style={{ backgroundColor: /^#[a-f0-9]{6}$/i.test(draft[key]) ? draft[key] : 'transparent' }} /><input id={`creative-${key}`} value={draft[key]} maxLength={7} onChange={event => edit({ [key]: event.target.value })} {...fieldProps(key)} /></span>{fieldError(key)}</label>)}</div>
        <label className="form-field creative-scale">主体占比 <output>{Math.round(draft.scale * 100)}%</output><input id="creative-scale" aria-label="主体占比" type="range" min={60} max={100} value={Math.round(draft.scale * 100)} onChange={event => edit({ scale: Number(event.target.value) / 100 })} /></label>
        <button className="text-button" onClick={() => { setTemplateName(''); setTemplateOpen(true); }}>将当前构图和配色另存模板</button>
        <p className="creative-copy-source">文案来源：{draft.copySource}</p>
        <section className="creative-versions"><h3><History size={16} />保存版本</h3><p>当前会话最多5版；刷新会清空。导出会先保存当前快照。</p>{[...state.versions].reverse().map(version => <button key={version.version} onClick={() => requestReplacement({ kind: 'version', value: version })}><span><strong>创意版本{version.version}</strong><small>{version.draft.headline}</small></span><span>载入</span></button>)}</section>
      </aside>
    </div>
    {replacement && <Modal title={replacement.kind === 'copy' ? '替换画布文案' : `载入创意版本${replacement.value.version}`} onClose={() => setReplacement(null)}><div className="modal-body"><p>{replacement.kind === 'copy' ? '将替换关联商品、标题和说明，图片与配色保留。当前未保存修改会被替换；图片与商品不一致时需重新确认。' : '将替换当前画布的图片、文案、尺寸与配色。当前未保存修改会被替换，已保存版本保留。'}</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setReplacement(null)}>继续编辑当前画布</button><button className="button primary" onClick={() => applyReplacement(replacement)}>确认载入画布</button></footer></Modal>}
    {templateOpen && <Modal title="另存版式模板" onClose={() => setTemplateOpen(false)}><div className="modal-body"><label className="form-field">模板名称<input value={templateName} maxLength={50} onChange={event => setTemplateName(event.target.value)} /></label><p>只保存构图和三种颜色，图片、文案和尺寸保留在画布中。</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setTemplateOpen(false)}>取消</button><button className="button primary" disabled={!templateName.trim() || ['background', 'textColor', 'accent'].some(key => errors[key])} onClick={() => { const template: CreativeTemplate = { id: crypto.randomUUID(), name: templateName.trim(), layout: draft.layout, background: draft.background, textColor: draft.textColor, accent: draft.accent }; setState(current => ({ ...current, templates: [...current.templates, template], draft: { ...current.draft, templateId: template.id } })); setTemplateOpen(false); notify('模板已保存在当前预览。'); }}>保存模板</button></footer></Modal>}
    {exportRequest && <Modal title="下载创意预览" onClose={() => setExportRequest(null)}><div className="modal-body"><p>{exportInfo}</p><p>已冻结这份PNG，后续编辑不会改变该下载文件。</p><ExportDownloadPanel request={exportRequest} downloadLabel="下载PNG预览" notify={notify} /></div><footer className="modal-footer"><button className="button secondary" onClick={() => setExportRequest(null)}>返回画布</button></footer></Modal>}
  </>;
}
