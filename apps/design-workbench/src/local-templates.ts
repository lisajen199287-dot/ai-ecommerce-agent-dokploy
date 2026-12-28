import type {Version} from './local-api.ts';
import type {Artifact} from './local-images.ts';
export type TemplateLayer={id:string;kind:'subject'|'text';x:number;y:number;width:number;height:number;role?:'headline'|'body'|'cta';font_size?:number;color?:string;align?:'left'|'center'|'right'};
export type TemplateLayout={format:'aiec-template-v1';canvas:{width:number;height:number;background:string};layers:TemplateLayer[]};
export type TemplateVersion={version:Version;name:string;dimensions:{width:number;height:number};style_tags:string[];layout_artifact:Artifact};
export type TemplateHead={id:string;current_version:Version;sequence:number;revision:number;archived:boolean;created_at:string;updated_at:string};
export type TemplateDetail={template_id:string;head:TemplateHead;template:TemplateVersion;layout:TemplateLayout;sequence:number;saved_at:string};
export type TemplateRow={head:TemplateHead;template:TemplateVersion};
export type TemplateRecord={template_id:string;template:TemplateVersion;sequence:number;saved_at:string};
export type TemplateStarter={name:string;style_tags:string[];layout:TemplateLayout};
export type TemplateDraft={id:string;expected:Version|null;name:string;tags:string;raw:string};
export const templateLabels={headline:'商品标题',body:'产品说明',cta:'查看详情',subject:'商品图位置'};
export const rawLayout=(v:TemplateLayout)=>JSON.stringify(v,null,2);

// Only known scalar attributes can reach the native SVG proof. Geometry errors
// remain editable, while unknown structures never enter the rendering tree.
export function readTemplateLayout(raw:string):TemplateLayout|null{
  try{
    if(new TextEncoder().encode(raw).byteLength>65536)return null;
    const v=JSON.parse(raw),keys=(o:object,k:string[])=>Object.keys(o).sort().join(',')===k.sort().join(',');
    const n=(x:unknown)=>typeof x==='number'&&Number.isSafeInteger(x)&&Math.abs(x)<=100000;
    const color=(x:unknown)=>typeof x==='string'&&/^#[\da-fA-F]{6}$/.test(x);
    if(!v||typeof v!=='object'||!keys(v,['format','canvas','layers'])||v.format!=='aiec-template-v1'||!v.canvas||!keys(v.canvas,['width','height','background'])||!n(v.canvas.width)||!n(v.canvas.height)||!color(v.canvas.background)||!Array.isArray(v.layers)||v.layers.length>12)return null;
    for(const l of v.layers){
      if(!l||typeof l!=='object'||!['subject','text'].includes(l.kind)||!keys(l,['id','kind','x','y','width','height',...(l.kind==='text'?['role','font_size','color','align']:[])])||typeof l.id!=='string'||!/^[A-Za-z][A-Za-z0-9_-]{0,39}$/.test(l.id)||!['x','y','width','height'].every(k=>n(l[k])))return null;
      if(l.kind==='text'&&(!['headline','body','cta'].includes(l.role)||!n(l.font_size)||!color(l.color)||!['left','center','right'].includes(l.align)))return null;
    }
    return v;
  }catch{return null;}
}

export function templateLayoutErrors(layout:TemplateLayout|null):string[]{
  if(!layout)return ['需要有效的aiec-template-v1 JSON：画布、商品图与文字位置。'];
  const c=layout.canvas,errors:string[]=[],roles=new Set<string>(),ids=new Set<string>();
  if(c.width<64||c.width>4096||c.height<64||c.height>4096||c.width*c.height>16_000_000)errors.push('画布每边64至4096像素，总计最多1600万像素。');
  for(const l of layout.layers){
    if(ids.has(l.id))errors.push('位置标识不能重复。');ids.add(l.id);
    const role=l.kind==='subject'?'subject':l.role!;
    if(roles.has(role))errors.push('商品图、标题、说明、行动文字各最多一个。');roles.add(role);
    if(l.x<0||l.y<0||l.width<1||l.height<1||l.x+l.width>c.width||l.y+l.height>c.height)errors.push(l.id+'：位置须完整位于画布内。');
    if(l.kind==='text'&&(l.font_size!<8||l.font_size!>400||l.font_size!>l.height))errors.push(l.id+'：字号8至400且不高于文字区域。');
  }
  if(!roles.has('subject')||!roles.has('headline'))errors.push('至少包含一个商品图位置和一个标题位置。');
  return [...new Set(errors)];
}

export const draftFromTemplate=(v:TemplateDetail):TemplateDraft=>({id:v.template_id,expected:v.head.current_version,name:v.template.name,tags:v.template.style_tags.join('，'),raw:rawLayout(v.layout)});
export function restoreTemplateDraft(raw:string|null):TemplateDraft|null{
  try{const v=JSON.parse(raw||'null');if(!v||!/^[-\da-f]{36}$/.test(v.id)||typeof v.name!=='string'||v.name.length>100||typeof v.tags!=='string'||v.tags.length>2500||typeof v.raw!=='string'||new TextEncoder().encode(v.raw).byteLength>65536)return null;
    if(v.expected!==null&&(!v.expected||typeof v.expected.id!=='string'||!Number.isSafeInteger(v.expected.revision)||v.expected.revision<1||!/^[a-f0-9]{64}$/.test(v.expected.sha256)))return null;
    return {id:v.id,expected:v.expected,name:v.name,tags:v.tags,raw:v.raw};
  }catch{return null;}
}
export const templateTags=(text:string)=>[...new Set(text.split(/[,，]/).map(s=>s.trim()).filter(Boolean))];
export function templateSearch(width:string,height:string,style:string,archived:boolean):string{
  const p=new URLSearchParams({limit:'20',archived:String(archived)});
  if(width.trim())p.set('width',width.trim());if(height.trim())p.set('height',height.trim());if(style.trim())p.set('style',style.trim());return p.toString();
}
