import type {CsvDocument} from '../data-preparation';
import {useState} from 'react';
import {ArrowRight,Check,ChevronRight,CloudRain,Eye,FileDown,MapPin,PenLine,Plus,ShoppingCart,Sparkles,Trash2,Users,Clock3} from 'lucide-react';
import {Modal} from '../components/Shared';
import {Field,CsvPicker} from './GrowthFields';
import {downloadFile} from '../growth-service';
import {keyOf} from '../growth-model';
import {sourceName} from '../member-model';
import type {TargetSource} from '../targeting-model';
import type {SavedTarget} from '../targeting-service';
import type {LookSource} from '../local-lookalike';
import {strategies,exampleProduct,contexts,contextName,behavior,regions,showCountry,dayNames,everyDay,zones,momentText,localStamp,parseTime,
  readEvents,makeTemplate,problem,productId,duration,suggestion,sceneName,type Draft,type Kind,type Event} from '../scene-model';

type Change=(change:Partial<Draft>)=>void;
const icons={cart:ShoppingCart,browse:Eye,rain:CloudRain,custom:PenLine};
const err=(e:unknown)=>e instanceof Error?e.message:'请检查行为记录。';
export function Trail({step}:{step:number}){
  return <ol className="sc-trail" aria-label="场景流程">{['设置触发条件','准备广告和行为','预览与试推'].map((name,i)=>
    <li key={name} className={i<=step?'on':''} aria-current={i===step?'step':undefined}><span>{i<step?<Check size={14}/>:i+1}</span>{name}{i<2&&<ChevronRight size={15}/>}</li>)}</ol>;
}
function Country({code,change,all=false}:{code:string;change:(s:string)=>void;all?:boolean}){
  return <Field label="国家或地区"><select value={code} onChange={e=>change(e.target.value)}>
    <option value="">{all?'全部地区':'未提供'}</option>
    {Object.entries(regions).map(([id,name])=><option key={id} value={id}>{name}</option>)}
    {code&&!regions[code]&&<option value={code}>{code}</option>}
  </select></Field>;
}
export function AdCard({headline,body}:{headline:string;body:string}){
  return <div className="sc-ad"><div><span className="sc-logo"><ShoppingCart size={16}/></span>店铺消息 <small>广告预览</small></div>
    <strong>{headline||'请填写标题'}</strong><p>{body||'请填写广告正文'}</p></div>;
}
function Summary({d,count,preview=false}:{d:Draft;count:number;preview?:boolean}){
  return <aside className="mp-panel sc-summary">
    <h2>{preview?'用户会看到什么？':'提醒条件预览'}</h2>
    {preview&&<AdCard headline={d.headline} body={d.body}/>}
    <div className="sc-info"><Users size={16}/><div><strong>{d.audienceName}</strong><p>当前画像中有 {count} 人符合人群条件</p></div></div>
    <div className="sc-info"><MapPin size={16}/><div><strong>{[d.country?showCountry(d.country):'全部地区',d.place.trim()].filter(Boolean).join(' · ')}</strong>
      <p>{d.product.trim()||'所选商品'} · {behavior(d)?contextName(behavior(d)):'待填写情境'}</p></div></div>
    <div className="sc-info"><Clock3 size={16}/><div><strong>{+d.delay?'发生后等待 '+duration(+d.delay):'符合条件后立即提醒'}</strong>
      <p>{+d.life>0?'行为在 '+duration(+d.life)+'后失效':'请填写行为有效期'}{+d.cooldown?'，同一场景 '+duration(+d.cooldown*60)+'内只提醒一次':''}。</p>
      {!!d.hours&&<p>{zones[d.zone]} {d.from} – {d.to}{d.to<d.from?'（次日）':''}</p>}
    </div></div>
    <p className="sc-note">仅在本机测试。会检查本批行为中的退订、付款和移出购物车记录，避免打扰会员。</p>
  </aside>;
}
type SettingsProps={d:Draft;change:Change;profile:TargetSource;profiles:LookSource[];targets:SavedTarget[];count:number;next:()=>void;
  example:()=>void;select:(id:string)=>void;audience:(id:string)=>void;editing:boolean};
export function Settings({d,change,profile,profiles,targets,count,next,example,select,audience,editing}:SettingsProps){
  const [advanced,expand]=useState(editing||d.hours||d.days.length!==7);
  const issue=problem(d);
  const choose=(kind:Kind)=>{
    if(d.kind===kind)return;
    const prior=suggestion(d);
    const sample=(d.product==='轻量折叠露营桌'&&d.sku==='DESK-01')||(d.product==='便携折叠伞'&&d.sku==='UMBRELLA-01');
    change({kind,...(sample?exampleProduct(kind):{}),delay:String(strategies[kind].wait),life:String(strategies[kind].life),
      ...(d.headline===prior.headline?{headline:''}:{}),...(d.body===prior.body?{body:''}:{})});
  };
  return <div className="sc-columns"><section className="mp-panel sc-stack sc-setup">
    <div className="mp-between sc-setting-title"><h2>什么时候推荐商品？</h2>
      {!editing&&(!d.product||['DESK-01','UMBRELLA-01'].includes(d.sku))&&<button className="text-button" onClick={example}><Sparkles size={15}/>填入示例</button>}</div>
    <div className="sc-templates">{(Object.keys(strategies) as Kind[]).map(k=>{
      const Icon=icons[k];return <button key={k} onClick={()=>choose(k)} aria-pressed={d.kind===k}><Icon size={18}/>{strategies[k].name}</button>;
    })}</div>
    {d.kind==='custom'&&<div className="sc-grid">
      <Field label="用户当时的情境"><input maxLength={80} placeholder="例如，正在筹备露营" value={d.custom} onChange={e=>change({custom:e.target.value})}/></Field>
      <Field label="你预计用户需要什么"><input maxLength={160} placeholder="例如，需要好收纳的装备" value={d.need} onChange={e=>change({need:e.target.value})}/></Field>
    </div>}
    <div className="sc-grid sc-conditions">
      <Field label="推广商品"><input value={d.product} maxLength={60} placeholder={d.kind==='rain'?'例如，便携折叠伞':'例如，轻量折叠露营桌'} onChange={e=>{
        const copy=suggestion(d);change({product:e.target.value,...(copy.headline===d.headline?{headline:''}:{}),...(copy.body===d.body?{body:''}:{})});
      }}/></Field>
      <Field label="商品编号（可选）"><input value={d.sku} maxLength={100} placeholder="留空时按商品名称匹配" onChange={e=>change({sku:e.target.value})}/></Field>
      <Field label="会员画像"><select value={profile.snapshot.version.id} onChange={e=>select(e.target.value)}>
        {profiles.map((p,i)=><option key={p.version.id} value={p.version.id}>{sourceName(p.name)} · 第 {profiles.length-i} 批</option>)}</select></Field>
      <Field label="目标人群"><select value={d.audience} onChange={e=>audience(e.target.value)}>
        <option value="">全部会员</option>
        {d.audience==='saved'&&<option value="saved">{d.audienceName}（已保存）</option>}
        {!!profile.tags.length&&<optgroup label="会员标签">{profile.tags.map(tag=><option key={tag.id} value={'tag:'+tag.id}>{tag.label}</option>)}</optgroup>}
        {!!targets.length&&<optgroup label="复用核心受众定向的筛选条件">{targets.map(t=><option key={t.version.id} value={'package:'+t.version.id}>{t.name}</option>)}</optgroup>}
      </select></Field>
      <Country code={d.country} all change={country=>change({country})}/>
      <Field label="所在地点或环境（可选）"><input value={d.place} maxLength={80} placeholder="如杭州、商场或通勤途中" onChange={e=>change({place:e.target.value})}/></Field>
    </div>
    <div className="sc-grid sc-three">
      <Field label="触发后等待（分钟）"><input type="number" min="0" max="43199" value={d.delay} onChange={e=>change({delay:e.target.value})}/></Field>
      <Field label="行为有效期（分钟）"><input type="number" min="1" max="43200" value={d.life} onChange={e=>change({life:e.target.value})}/></Field>
      <Field label="每人提醒间隔（小时）"><input type="number" min="0" max="720" value={d.cooldown} onChange={e=>change({cooldown:e.target.value})}/></Field>
    </div>
    <details className="sc-details" open={advanced} onToggle={e=>expand(e.currentTarget.open)}>
      <summary>活动日期与可推送时段 <small>{d.start} 至 {d.end} · {d.hours?d.from+' – '+d.to:'全天'}</small></summary>
      <div className="sc-grid">
        <Field label="场景名称"><input maxLength={90} value={d.name} placeholder={d.product?sceneName(d):'默认使用商品和情境名称'} onChange={e=>change({name:e.target.value})}/></Field>
        <Field label="时区"><select value={d.zone} onChange={e=>change({zone:e.target.value})}>{Object.entries(zones).map(([v,t])=><option value={v} key={v}>{t}</option>)}</select></Field>
        <Field label="开始日期"><input type="date" value={d.start} onChange={e=>change({start:e.target.value})}/></Field>
        <Field label="结束日期（含当天）"><input type="date" value={d.end} onChange={e=>change({end:e.target.value})}/></Field>
      </div>
      <div className="sc-days">{everyDay.map(day=><button key={day} aria-label={'星期'+dayNames[day]} aria-pressed={d.days.includes(day)}
        onClick={()=>change({days:d.days.includes(day)?d.days.filter(v=>v!==day):[...d.days,day]})}>{dayNames[day]}</button>)}</div>
      <label className="sc-check"><input type="checkbox" checked={d.hours} onChange={e=>change({hours:e.target.checked})}/>只在指定时段内触发和推送</label>
      {d.hours&&<div className="sc-grid">
        <Field label="从"><input type="time" value={d.from} onChange={e=>change({from:e.target.value})}/></Field>
        <Field label={d.to<d.from?'到次日（不含）':'到（不含）'}><input type="time" value={d.to} onChange={e=>change({to:e.target.value})}/></Field>
      </div>}
    </details>
    <div className="mp-between sc-actions"><small className={issue&&d.product?'sc-warn':''}>{issue||(!count?'当前人群没有符合条件的会员，请调整筛选。':count+' 人符合人群条件，下一步核对实际行为。')}</small>
      <button className="button primary" disabled={!!issue||!count} onClick={next}>准备广告和行为<ArrowRight size={16}/></button></div>
  </section><Summary d={d} count={count}/></div>;
}

type ActionsProps={d:Draft;change:Change;count:number;ids:string[][];keys:string[];headers:string[];events:Event[];replace:(rows:Event[])=>void;
  back:()=>void;save:()=>void;test:()=>void;example:()=>void;dirty:boolean};
export function ActionEditor({d,change,count,ids,keys,headers,events,replace,back,save,test,example,dirty}:ActionsProps){
  const [adding,add]=useState(false),[upload,file]=useState(false),[reading,mark]=useState(false),[name,setName]=useState(''),[error,warn]=useState('');
  const problemText=problem(d,true);
  const load=(doc:CsvDocument,filename:string)=>{
    mark(false);
    try{replace(readEvents(doc,keys,headers,d.zone));setName(filename);warn('');}catch(e){warn(err(e));}
  };
  return <div className="sc-columns">
    <section className="mp-panel sc-stack">
      <div className="mp-between"><h2>准备广告内容</h2><button className="text-button" onClick={()=>change(suggestion(d))}><Sparkles size={15}/>使用推荐文案</button></div>
      <Field label="广告标题"><input maxLength={80} value={d.headline} onChange={e=>change({headline:e.target.value})}/></Field>
      <Field label="广告正文"><textarea rows={2} maxLength={1000} value={d.body} onChange={e=>change({body:e.target.value})}/></Field>
      <div className="mp-between sc-divider"><div><h2>用户发生了什么行为？</h2><p>用虚拟行为验证场景。{d.kind==='browse'?'多次浏览指已汇总的行为，单次浏览不会触发。':d.kind==='rain'?'请提供已知的雨天通勤记录，系统不会查询实时天气。':'地点和时间均取自行为记录。'}</p></div>
        {!events.length&&<button className="button secondary" onClick={()=>{example();file(false);warn('');mark(false);}}>填入测试行为</button>}</div>
      <div className="mp-inline">
        <button className="button secondary" disabled={events.length>=500} onClick={()=>{warn('');add(true);}}><Plus size={15}/>手动添加</button>
        <button className="text-button" onClick={()=>{file(!upload);warn('');mark(false);}}>{upload?'收起导入':'导入 CSV'}</button>
        <button className="text-button" onClick={()=>downloadFile('场景行为示例.csv',makeTemplate(headers,d,ids))}><FileDown size={15}/>下载示例</button>
        {!!events.length&&<button className="text-button" onClick={()=>{replace([]);setName('');warn('');}}>清空本次行为</button>}
      </div>
      {upload&&<div className="sc-upload"><CsvPicker name={name} onClear={()=>{mark(true);setName('');warn('');}} onFile={load}/>
        <p>最多 500 条，导入成功会替换本次列表。导入失败时可收起导入，继续使用原列表。支持「20分钟前」或按{zones[d.zone]}填写日期和时间。示例含当前画像中的会员 ID。</p></div>}
      {error&&<div className="mp-error" role="alert">{error} 原列表保留。</div>}
      {!!events.length&&<div>
        <small>{events.length} 条行为 · {new Set(events.map(e=>keyOf(e.consumer_identity))).size} 位会员 · {zones[d.zone]}</small>
        <div className="sc-events">{events.map((event,i)=><div className="sc-event" key={i}>
          <div><b>{event.consumer_identity.join(' / ')}</b><small>{momentText(event.occurred_at,d.zone)}</small></div>
          <div>{contextName(event.context)}<small>{showCountry(event.country)}{event.place?' · '+event.place:''} · {event.product_id||'未填写商品'}</small></div>
          <button aria-label={'删除第 '+(i+1)+' 条行为'} className="text-button" onClick={()=>replace(events.filter((_,n)=>n!==i))}><Trash2 size={15}/></button>
        </div>)}</div></div>}
      {dirty&&<p className="sc-warn">场景设置已修改，请核对原行为的商品、时间和地区是否仍适用。</p>}
      {problemText&&<div role="alert" className="mp-error">{problemText}</div>}
      <div className="mp-between sc-actions"><button className="text-button" onClick={back}>返回调整条件</button><div className="mp-inline">
        <button className="button secondary" disabled={!!problemText} onClick={save}>仅保存场景</button>
        <button className="button primary" disabled={!!problemText||!events.length||!!error||reading} onClick={test}>预览推送名单<ArrowRight size={16}/></button>
      </div></div>
      <small>预览会保存场景和测试记录。确认试推后，消息才会发到本机收件箱。</small>
    </section>
    <Summary d={d} count={count} preview/>
    {adding&&<AddEvent d={d} ids={ids} close={()=>add(false)} append={event=>{replace([...events,event]);add(false);}}/>}
  </div>;
}
function AddEvent({d,ids,close,append}:{d:Draft;ids:string[][];close:()=>void;append:(event:Event)=>void}){
  const [index,pick]=useState(0),[time,setTime]=useState(localStamp(Date.now(),d.zone).slice(0,16)),[country,setCountry]=useState(d.country||'CN');
  const [place,setPlace]=useState(d.place),[kind,setKind]=useState(behavior(d)),[product,setProduct]=useState(productId(d)),[error,warn]=useState('');
  const choices=Array.from(new Set([behavior(d),...Object.keys(contexts)]));
  return <Modal title="添加一条测试行为" onClose={close}><form className="mp-form sc-stack" onSubmit={e=>{
    e.preventDefault();
    try{
      const at=parseTime(time,d.zone);if(Date.parse(at)>Date.now())throw new Error('请填写已经发生的行为。');
      append({consumer_identity:ids[index],occurred_at:at,context:kind,product_id:product.trim()||null,event_id:crypto.randomUUID(),country:country||null,place:place.trim()||null});
    }catch(e){warn(err(e));}
  }}>
    <div className="sc-grid">
      <Field label="会员 ID"><select value={index} onChange={e=>pick(+e.target.value)}>{ids.map((id,i)=><option key={i} value={i}>{id.join(' / ')}</option>)}</select></Field>
      <Field label={'发生时间（'+zones[d.zone]+'）'}><input type="datetime-local" required value={time} onChange={e=>setTime(e.target.value)}/></Field>
      <Country code={country} change={setCountry}/>
      <Field label="地点或环境"><input value={place} maxLength={80} onChange={e=>setPlace(e.target.value)}/></Field>
      <Field label="当前行为"><select value={kind} onChange={e=>setKind(e.target.value)}>{choices.map(v=><option key={v} value={v}>{contextName(v)}</option>)}</select></Field>
      <Field label="发生行为的商品编号"><input value={product} maxLength={200} onChange={e=>setProduct(e.target.value)}/></Field>
    </div>
    {error&&<div className="mp-error" role="alert">{error}</div>}
    <div className="mp-actions"><button type="button" className="button secondary" onClick={close}>取消</button><button className="button primary">添加行为</button></div>
  </form></Modal>;
}
