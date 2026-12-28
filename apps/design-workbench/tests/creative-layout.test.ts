import test from 'node:test';
import assert from 'node:assert/strict';
import {arrange,copyForLayers,linesFor,presets,sizeOf,visualPlan} from '../src/creative-layout.ts';
import {templateLayoutErrors} from '../src/local-templates.ts';

test('standard artwork dimensions and designer layouts stay inside the canvas',()=>{
  assert.deepEqual(presets.map(sizeOf),['1080 × 1080','1080 × 1350','1200 × 628']);
  for (const item of presets) assert.deepEqual(templateLayoutErrors(item.layout),[]);
  for (const position of ['above','left','right'] as const) {
    for (const size of [[64,64],[720,1280],[1440,810],[1200,1200]]) {
      const layout=arrange(size[0],size[1],position,'#123456');
      assert.deepEqual(templateLayoutErrors(layout),[]);
      const [subject,title,body]=layout.layers;
      assert.ok(title.y+title.height<=body.y);
      assert.ok(subject.x+subject.width<=title.x || title.x+title.width<=subject.x || body.y+body.height<=subject.y);
    }
  }
});
test('headline-only templates retain the AI copy, and CTA is taken from the input',()=>{
  const layout=arrange(900,1280,'above','#123456');
  const copy={title:'帆布鞋',text:'日常通勤，橡胶鞋底。来试试吧！'};
  assert.deepEqual(copyForLayers(layout,copy),{headline:'帆布鞋',body:copy.text,cta:''});
  layout.layers.push({...layout.layers[2],id:'cta',role:'cta'});
  assert.deepEqual(copyForLayers(layout,copy),{headline:'帆布鞋',body:'日常通勤，橡胶鞋底。',cta:'来试试吧！'});
  layout.layers=layout.layers.slice(0,2);
  assert.equal(copyForLayers(layout,copy).headline,copy.text);
});
test('mixed text wraps without losing words, starting with punctuation or splitting surrogate pairs',()=>{
  const measure=(text:string)=>Array.from(text).length;
  const lines=linesFor('通勤帆布鞋，晴天出门☀\nHello shoes! 👟',5,measure);
  assert.ok(lines.every(s=>measure(s)<=5 && !/^[，。！!]/.test(s)));
  assert.equal(lines.join('').replaceAll(' ',''),'通勤帆布鞋，晴天出门☀Helloshoes!👟');
});

test('fresh, edited, restored and imported drafts always request the full poster',()=>{
  const copy={prompt:'日常通勤卖点图',style:'场景种草',title:'通勤',text:'从家到公司。',risks:[]};
  assert.deepEqual(visualPlan(presets[0],'photo',copy),
    {prompt:'日常通勤卖点图',title:'通勤',text:'从家到公司。',cutoutId:'photo',templateId:'square',templateVersion:''});
  const restored={...copy,prompt:undefined,imageEnabled:false};
  assert.equal(visualPlan(presets[0],'photo',restored).cutoutId,'photo');
  assert.equal(visualPlan(presets[1],'',copy).templateId,'portrait');
  assert.equal(visualPlan(presets[2],'photo',{...copy,text:'新文案'}).text,'新文案');
  const custom={...presets[0],id:'template',version:{id:'custom-v2',revision:2,sha256:'abc'}};
  assert.equal(visualPlan(custom,'photo',restored).templateVersion,'custom-v2');
  assert.equal(visualPlan(custom,'photo',restored).cutoutId,'photo');
});
test('the visual request does not contain arbitrary files, addresses or tracking data',()=>{
  const plan=visualPlan(presets[2],'product-id',{prompt:'',title:'',text:'画一张日常通勤图',style:'说明',risks:[]});
  assert.equal(plan.prompt,'画一张日常通勤图');
  assert.deepEqual(Object.keys(plan).sort(),['cutoutId','prompt','templateId','templateVersion','text','title']);
});
