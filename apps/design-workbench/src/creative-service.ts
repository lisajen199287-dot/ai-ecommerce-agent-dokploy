import type {VisualPlan} from './creative-layout';
import type {Context} from './integration-service';
import {command, localRequest, type Page, type Version} from './local-api';
import {imageInput, verifiedArtifactBytes, type Artifact, type ImageSource, type ImageSetup, type ImageJob, type ImageResult} from './local-images';
import type {TemplateLayout} from './local-templates';

export type Design = {id:string; version?:Version; name:string; tags:string[]; layout:TemplateLayout; background?:Artifact|null; preview?:Artifact|null};
export type SavedDesign = Design & {archived:boolean; revision:number; version:Version};
export type AdCopy = {prompt?:string; picked?:boolean; title:string; text:string; style:string; risks:{term:string}[]};
export type Cutout = {id:string; png:Blob; original:Blob};
const root = (ctx:Context) => '/local/workspaces/' + encodeURIComponent(ctx.workspace);
const base = (ctx:Context) => '/v1/workspaces/' + encodeURIComponent(ctx.workspace);

export async function readAsset(ctx:Context, artifact:Artifact) {
  const bytes = await verifiedArtifactBytes(ctx.workspace, ctx.session.token, artifact);
  return new Blob([bytes], {type:artifact.media_type});
}

export async function uploadImage(ctx:Context, file:File) {
  if (!['image/jpeg','image/png','image/webp'].includes(file.type) || !file.size || file.size > 12_000_000)
    throw new Error('请选择 12 MB 以内的 JPG、PNG 或 WebP 图片。');
  const form = new FormData();
  form.append('purpose','image');
  form.append('file',file);
  const artifact = await localRequest<Artifact>(base(ctx)+'/artifacts',ctx.session.token,{
    method:'POST', headers:{'Idempotency-Key':crypto.randomUUID()}, body:form,
  });
  return localRequest<ImageSource>(root(ctx)+'/images/sources/'+artifact.version.id,ctx.session.token);
}

export async function getCutout(ctx:Context, id:string):Promise<Cutout> {
  const result = await localRequest<ImageResult>(root(ctx)+'/images/results/'+encodeURIComponent(id),ctx.session.token);
  const [png, original] = await Promise.all([readAsset(ctx,result.result.data.transparent_image),readAsset(ctx,result.source_image)]);
  return {id,png,original};
}

export async function removeBackground(ctx:Context, file:File, signal:AbortSignal) {
  const token = ctx.session.token;
  const setup = await localRequest<ImageSetup>(root(ctx)+'/images/setup',token);
  if (!setup.enabled) throw new Error('抠图模型未就绪，请检查服务的模型文件和运行环境。');
  const source = await uploadImage(ctx,file);
  signal.throwIfAborted();
  const payload = imageInput(source,setup);
  const key = crypto.randomUUID();
  await command(root(ctx)+'/images/authorizations',token,{...payload,confirmed_public_or_fictional:true},'POST',key+':authorization');
  let job = await command<ImageJob>(base(ctx)+'/images:remove-background',token,payload,'POST',key+':compute');
  const deadline = Date.now()+150000;
  while (['queued','running'].includes(job.state)) {
    if (Date.now()>deadline) throw new Error('抠图超时，请稍后重新上传。');
    await new Promise(resolve => setTimeout(resolve,700));
    job = await localRequest<ImageJob>(base(ctx)+'/jobs/'+job.id,token,{signal});
  }
  if (job.state !== 'succeeded' || !job.output_version) throw new Error(job.problems?.[0]?.detail || '未能识别商品，请使用主体清晰的图片再试。');
  return getCutout(ctx,job.output_version.id);
}

export function reviewAd(ctx:Context, text:string, signal:AbortSignal) {
  return localRequest<AdCopy['risks']>(root(ctx)+'/guided-copy/check',ctx.session.token,{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text}),signal,
  });
}

export async function generateAd(ctx:Context, prompt:string, style:string, signal:AbortSignal):Promise<AdCopy> {
  const copy = await localRequest<AdCopy>(root(ctx)+'/guided-copy/creative',ctx.session.token,{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({prompt,style}),signal,
  });
  return {...copy,prompt};
}

export async function generateVisual(ctx:Context, plan:VisualPlan, signal:AbortSignal) {
  const r = await fetch('./__aiec'+root(ctx)+'/guided-copy/visual',{
    method:'POST',headers:{'Content-Type':'application/json','X-AIEC-Local':'1',Authorization:'Bearer '+ctx.session.token},
    body:JSON.stringify(plan),signal,
  });
  if (!r.ok) {
    const error = await r.json().catch(()=>null);
    throw new Error(error?.detail || '生图未完成，请先核对用量再重试。');
  }
  const model=r.headers.get('X-AIEC-Image-Model');
  if (!model || !r.headers.get('content-type')?.startsWith('image/png')) throw new Error('未收到有效的 AI 生图结果。');
  const image=await r.blob();
  if (!image.size) throw new Error('未收到生成的图片，请检查网关配置。');
  return image;
}

export async function catalog(ctx:Context, archived=false) {
  const items:SavedDesign[] = [];
  let cursor:string|null = null;
  do {
    const page:Page<SavedDesign> = await localRequest(root(ctx)+'/creative-library?archived='+archived+
      (cursor?'&cursor='+encodeURIComponent(cursor):''), ctx.session.token);
    items.push(...page.items);
    cursor = page.page.has_more ? page.page.next_cursor : null;
  } while (cursor);
  return items;
}

export async function checkDesign(ctx:Context, design:Design) {
  if (!design.version) return;
  const current = await localRequest<SavedDesign>(root(ctx)+'/creative-library/'+design.id,ctx.session.token);
  if (current.archived || current.version.id !== design.version.id)
    throw new Error('这套模板已经变更，请刷新页面后重新选择。');
}

export function saveDesign(ctx:Context, draft:Design, old?:SavedDesign) {
  return command<SavedDesign>(root(ctx)+'/creative-library/'+(old?.id || crypto.randomUUID()),ctx.session.token,
    {name:draft.name.trim(),tags:draft.tags,layout:draft.layout,background:draft.background?.version || null,
     expected:old?.version || null},'PUT',crypto.randomUUID());
}

export function archiveDesign(ctx:Context, item:SavedDesign) {
  return command(root(ctx)+'/templates/'+item.id+':archive',ctx.session.token,
    {expected_revision:item.revision,archived:!item.archived});
}
