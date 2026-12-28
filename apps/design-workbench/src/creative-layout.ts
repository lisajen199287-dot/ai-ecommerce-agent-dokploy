import {creativeFormats,fitImage,type Box} from './creative-model.ts';
import type {AdCopy,Design} from './creative-service';
import type {TemplateLayer,TemplateLayout} from './local-templates';

export const placements = {above:'上文下图',left:'左文右图',right:'左图右文'};
export type Placement = keyof typeof placements;

export function arrange(width:number,height:number,position:Placement,ink:string,background='#ffffff'):TemplateLayout {
  const vertical = position==='above', x = position==='right' ? .535 : .065;
  function box(a:number,b:number,w:number,h:number) {
    return {x:Math.round(width*a),y:Math.round(height*b),width:Math.round(width*w),height:Math.round(height*h)};
  }
  const text = (role:'headline'|'body',rect:Box,size:number):TemplateLayer => ({
    id:role,kind:'text',role,...rect,color:ink,align:vertical?'center':'left',
    font_size:Math.max(8,Math.min(rect.height,Math.round(Math.min(width,height)*size))),
  });
  return {format:'aiec-template-v1',canvas:{width,height,background},layers:[
    {id:'subject',kind:'subject',...(vertical?box(.073,.413,.854,.536):box(position==='right'?.025:.504,.065,.465,.87))},
    text('headline',vertical?box(.058,.062,.884,.125):box(x,.118,.398,.276),vertical?.084:.091),
    text('body',vertical?box(.081,.205,.838,.193):box(x,.44,.398,.435),vertical?.038:.047),
  ]};
}

function preset(id:keyof typeof creativeFormats,name:string,tag:string,position:Placement,ink:string,bg:string):Design {
  const {width,height}=creativeFormats[id];
  return {id,name,tags:[tag],layout:arrange(width,height,position,ink,bg)};
}
export const presets = [
  preset('square','奶油方图','柔和','above','#543020','#fff1dc'),
  preset('portrait','森系竖图','自然','above','#f2ffe9','#0c4339'),
  preset('landscape','晴空横图','清新','left','#113264','#e4f1ff'),
];
export const sizeOf = (d:Design) => d.layout.canvas.width+' × '+d.layout.canvas.height;
export function copyForLayers(layout:TemplateLayout, copy:Pick<AdCopy,'text'|'title'>) {
  const body = layout.layers.some(l=>l.role==='body');
  let text = copy.text.trim(), cta = '';
  if (layout.layers.some(l=>l.role==='cta')) {
    const final = text.match(/(?<=[。！？!?])([^。！？!?]{2,16}[。！？!?]?)$/u);
    if (final) { cta=final[0]; text=text.slice(0,-cta.length); }
  }
  return {headline:body?copy.title.trim():text,body:body?text:'',cta};
}

// Break Chinese at character boundaries and keep short Latin words together.
export function linesFor(text:string, width:number, measure:(line:string)=>number) {
  const lines:string[]=[];
  for (const paragraph of text.split(/\r?\n/)) {
    let line='';
    for (const token of paragraph.match(/[a-zA-Z0-9]+|./gu) || []) {
      if (line && measure(line+token)>width) {
        if (/^[，。！？、；：,.!?]$/u.test(token) && Array.from(line).length>1) {
          const chars=Array.from(line), last=chars.pop()!;
          lines.push(chars.join('').trimEnd());
          line=last;
        } else { lines.push(line.trimEnd()); line=''; }
      }
      for (const char of token) {
        if (line && measure(line+char)>width) { lines.push(line.trimEnd()); line=''; }
        if (line || char.trim()) line+=char;
      }
    }
    lines.push(line.trimEnd());
  }
  return lines;
}

function typeset(g:CanvasRenderingContext2D,l:TemplateLayer,text:string) {
  const headline=l.role==='headline';
  const measure=(line:string)=>g.measureText(line).width;
  const font=(size:number)=>{g.font=(headline?750:500)+' '+size+'px "PingFang SC","Microsoft YaHei",sans-serif';};
  const minimum=Math.min(l.font_size!,Math.max(8,Math.round(Math.min(g.canvas.width,g.canvas.height)*.016)));
  let chosen=0, lines:string[]=[];
  for (let low=minimum,high=l.font_size!;low<=high;) {
    const size=Math.floor((low+high)/2);
    font(size);
    const result=linesFor(text,l.width,measure);
    if ((1+(result.length-1)*1.38)*size<=l.height && result.every(a=>measure(a)<=l.width)) {
      chosen=size; lines=result; low=size+1;
    } else high=size-1;
  }
  if (!chosen) throw new Error('文字超出模板，请缩短文案或改用文字区域更大的模板。');
  font(chosen);
  g.fillStyle=l.color!;
  g.textBaseline='middle';
  g.textAlign=l.align!;
  const x=l.x+(l.align==='center'?l.width/2:l.align==='right'?l.width:0);
  const h=(lines.length-1)*chosen*1.38;
  const top=l.y+(headline ? l.height-(h+chosen)/2 : chosen/2);
  lines.forEach((s,i)=>g.fillText(s,x,top+i*chosen*1.38));
}

function studio(g:CanvasRenderingContext2D,id:string,box:Box) {
  const dark=id==='portrait',wide=id==='landscape';
  const cx=box.x+box.width*.5,cy=box.y+box.height*.52;
  const r=Math.min(box.width*.55,box.height*.647);
  const light=g.createLinearGradient(cx-r,cy-r,cx+r,cy+r);
  light.addColorStop(0,dark?'#76aa7b':wide?'#bed8ff':'#ffcb90');
  light.addColorStop(1,dark?'#174939':wide?'#eef7ff':'#ffe8c8');
  g.fillStyle=light;
  g.beginPath();g.arc(cx,cy,r,0,Math.PI*2);g.fill();
  g.lineWidth=r*.005;g.strokeStyle=dark?'#c1eda952':'#ffffffc9';
  g.beginPath();g.arc(cx,cy,r*1.09,0,Math.PI*2);g.stroke();
  const shadow=g.createRadialGradient(0,0,0,0,0,1);
  shadow.addColorStop(0,'#14201632');shadow.addColorStop(1,'#14201600');
  g.save();g.translate(cx,box.y+box.height*.95);g.scale(r*.93,r*.12);
  g.fillStyle=shadow;g.fillRect(-1,-1,2,2);g.restore();
}

function placeholder(g:CanvasRenderingContext2D,box:Box,color:string) {
  const s=Math.min(box.width,box.height)/100;
  g.save();g.translate(box.x+box.width/2,box.y+box.height/2);g.scale(s,s);
  g.fillStyle='#ffffff44';g.strokeStyle=color;g.globalAlpha=.6;
  g.lineWidth=1.6;g.lineJoin='round';g.lineCap='round';
  g.beginPath();g.moveTo(-22,-16);g.lineTo(22,-16);g.lineTo(26,29);g.lineTo(-26,29);g.closePath();g.fill();g.stroke();
  g.beginPath();g.moveTo(-10,-9);g.lineTo(-10,-23);g.arc(0,-23,10,Math.PI,Math.PI*2);g.lineTo(10,-9);g.stroke();
  g.restore();
}

export type VisualPlan = {
  prompt:string; title:string; text:string; cutoutId:string; templateId:string; templateVersion:string;
};

export function visualPlan(design:Design, cutoutId:string, copy:AdCopy):VisualPlan {
  return {
    prompt:copy.prompt?.trim() || copy.title.trim() || copy.text.trim(),
    title:copy.title.trim(), text:copy.text.trim(), cutoutId, templateId:design.id,
    templateVersion:design.version?.id || '',
  };
}

// Canvas is only used for a draft layout. A downloadable poster must come from Seedream.
export async function previewTemplate(design:Design,background?:Blob,subject?:Blob,copy?:AdCopy,mini=false) {
  const {canvas,layers}=design.layout;
  const sheet=document.createElement('canvas');
  const scale=Math.min(1,(mini?360:960)/Math.max(canvas.width,canvas.height));
  sheet.width=Math.round(canvas.width*scale); sheet.height=Math.round(canvas.height*scale);
  const g=sheet.getContext('2d');
  if (!g) throw new Error('当前浏览器无法绘图。');
  g.scale(scale,scale);
  g.fillStyle=canvas.background;g.fillRect(0,0,canvas.width,canvas.height);
  g.imageSmoothingQuality='high';
  if (background) {
    const img=await createImageBitmap(background);
    try { g.drawImage(img,0,0,canvas.width,canvas.height); } finally { img.close(); }
  } else if (presets.some(p=>p.id===design.id)) studio(g,design.id,layers.find(l=>l.kind==='subject')!);
  const ink=layers.find(l=>l.role==='headline')!.color!;
  const words=copy && copyForLayers(design.layout,copy);
  for (const l of layers) {
    if (l.kind==='subject') {
      if (!subject) { placeholder(g,l,ink); continue; }
      const img=await createImageBitmap(subject);
      try {
        const rect=fitImage(img.width,img.height,l)!;
        g.drawImage(img,rect.x,rect.y,rect.width,rect.height);
      } finally { img.close(); }
    } else if (words) {
      if (words[l.role!]) typeset(g,l,words[l.role!]);
    } else if (mini || l.role==='cta' || l.width < 170 || l.height<22) {
      const w=l.width*(l.role==='headline'?.72:.86);
      const h=Math.min(l.font_size!*.85,l.height*.33);
      g.fillStyle=l.color!;
      g.fillRect(l.x+(l.align==='center'?(l.width-w)/2:l.align==='right'?l.width-w:0),l.y+l.height*.45,w,h);
    } else typeset(g,l,l.role==='headline'?'商品名称':'这里将展示 AI 生成的文案');
  }
  return new Promise<Blob>((resolve,reject)=>sheet.toBlob(blob=>blob?resolve(blob):reject(new Error('模板预览失败。')),'image/png'));
}
