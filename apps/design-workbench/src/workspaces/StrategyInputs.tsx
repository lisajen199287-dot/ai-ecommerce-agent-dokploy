import {useState} from 'react';
import {Plus,Trash2} from 'lucide-react';
import {Field,CsvPicker} from './GrowthFields';
import {sourceName} from '../member-model';
import {downloadFile} from '../growth-service';
import type {LookSource} from '../local-lookalike';
import {specs,today,sample,emptyRow,importSheet,options,toCSV,orderProducts,type Draft} from '../guided-strategy';

type Editor={d:Draft;set:(patch:Partial<Draft>)=>void};
const currencies=['CNY','USD','EUR','GBP','SGD','MYR','THB','IDR','VND','PHP','JPY'];
const width=(col:string)=>col.endsWith('日期')?150:['商品','创意','广告位'].includes(col)?140:col==='订单状态'||col==='最近行为'?116:96;

function InputTable({d,set,i,block}:Editor&{i:number;block:(flag:boolean)=>void}){
  const [expanded,expand]=useState(false),[file,name]=useState(''),[problem,warn]=useState('');
  const [attempt,reset]=useState(0),[pending,wait]=useState(false);
  const {columns,help,name:title}=specs[d.kind].sheets[i];
  const rows=d.tables[i],count=rows.filter(row=>row.some(v=>v.trim())).length;
  function replace(next:string[][],fromFile=false){
    const patch:Partial<Draft>={tables:d.tables.map((t,j)=>j===i?next:t)};
    if(d.kind==='repurchase'){
      const products=orderProducts(next);
      if(fromFile||!d.product)patch.product=products.includes(d.product)?d.product:products.length===1?products[0]:'';
    }
    set(patch);
  }
  const template=()=>downloadFile(title+'-示例.csv',toCSV({name:title,columns,rows:sample(d.kind,today()).tables[i]}));
  function resetPicker(){reset(n=>n+1);wait(false);block(false);warn('');}
  return <div className="gs-source">
    <div className="mp-between">
      <div><strong>{title}</strong>{count>0&&<span className="gs-count">{count} 条{file?' · '+file:''}</span>}
        <small>{columns.join('、')}</small>
      </div>
      <div className="mp-inline">
        <button className="text-button" onClick={template}>下载示例</button>
        <button className="text-button" onClick={()=>expand(!expanded)}>{expanded?'收起表格':count?'查看数据':'手动填写'}</button>
        <CsvPicker key={attempt} name={count?'重新上传':'上传 CSV'} onClear={()=>{wait(true);block(true);warn('');}}
          onFile={(doc,filename)=>{
            try{
              const values=importSheet(doc,columns);
              replace(values,true);name(filename);expand(false);resetPicker();
            }catch(e){warn((e as Error).message);}
          }}/>
      </div>
    </div>
    {pending&&<div className="mp-inline"><small role={problem?'alert':undefined}>{problem}</small>
      <button className="text-button" onClick={resetPicker}>取消本次导入</button></div>}
    {expanded&&<>
      <p>{d.kind==='launch'?'每条创意填一行。未投放过的创意只需填渠道、广告位和创意。':help}</p>
      <div className="gs-scroll"><table className="gs-table gs-edit"><thead><tr>
        {columns.map(c=><th key={c} style={{minWidth:width(c)}}>{c}</th>)}<th>移除</th>
      </tr></thead><tbody>{rows.map((row,n)=><tr key={n}>{columns.map((col,j)=>{
        const write=(value:string)=>replace(rows.map((r,k)=>k===n?r.map((v,h)=>j===h?value:v):r));
        const label=title+'第 '+(n+1)+' 行'+col;
        return <td key={col}>{options[col]?<select aria-label={label} value={row[j]} onChange={e=>write(e.target.value)}>
          {!options[col].includes(row[j])&&<option value={row[j]}>{row[j]||'请选择'}</option>}
          {options[col].map(v=><option key={v}>{v}</option>)}</select>:
          <input aria-label={label} maxLength={160} type={col.endsWith('日期')?'date':'text'} value={row[j]} placeholder={col} onChange={e=>write(e.target.value)}/>}</td>;
      })}<td><button className="text-button" aria-label={'删除第 '+(n+1)+' 行'} onClick={()=>{replace(rows.length===1?[emptyRow(columns)]:rows.filter((_,j)=>j!==n));if(rows.length===1)name('');}}><Trash2 size={15}/></button></td></tr>)}</tbody></table></div>
      <button className="text-button" disabled={rows.length>=500} onClick={()=>replace([...rows,emptyRow(columns)])}><Plus size={15}/>添加一行</button>
    </>}
  </div>;
}

export function StrategyInputs({d,set,sources,block}:Editor&{sources:LookSource[];block:(index:number,value:boolean)=>void}){
  const spec=specs[d.kind],p=d.params,launch=d.kind==='launch',harvest=d.kind==='harvest',repeat=d.kind==='repurchase';
  const profile=sources.find(s=>s.version.id===d.profile?.id);
  const tags=profile?.fields.filter(f=>f.type==='boolean'&&f.id.startsWith('tag:')&&f.sensitivity==='ordinary')||[];
  const productNames=repeat?orderProducts(d.tables[0]):[];
  const field=([key,label,placeholder]:string[])=>(
    <Field label={label} key={key}>
      <input value={p[key]} maxLength={140} inputMode={['audience','selling'].includes(key)?'text':'decimal'} placeholder={placeholder}
        onChange={e=>set({params:{...p,[key]:e.target.value}})}/>
    </Field>);
  const common=spec.fields.filter(([k])=>['audience','selling','budget','cpa','margin'].includes(k));
  const extra=spec.fields.filter(v=>!common.includes(v));
  const rules=launch?'可补充两期市场需求量':harvest?'最近 '+p.window+' 天的行为':repeat?'提前 '+p.lead+' 天提醒，优惠不超过 '+p.coupon+'%':
    '未活跃 '+p.idle+' 天开始召回，'+p.priority+' 天重点召回';
  return <>
    {(launch||harvest)&&<div className="gs-fields gs-main">
      <Field label="商品名称"><input value={d.product} maxLength={100} placeholder="例如，轻量折叠露营桌" onChange={e=>set({product:e.target.value})}/></Field>
      {launch&&<Field label="目标市场"><input value={d.market} maxLength={60} onChange={e=>set({market:e.target.value})}/></Field>}
      {common.map(v=>field(v as string[]))}
    </div>}
    {spec.sheets.map((s,i)=><InputTable key={s.name} d={d} set={set} i={i} block={flag=>block(i,flag)}/>)}
    {repeat&&!!productNames.length&&<Field label="要分析的商品"><select value={productNames.includes(d.product)?d.product:''} onChange={e=>set({product:e.target.value})}>
      <option value="">从订单中选择商品</option>{productNames.map(v=><option key={v}>{v}</option>)}
    </select></Field>}
    <details className="gs-scope">
      <summary>调整条件 <small>{rules} · {d.asOf} · {d.currency}{profile?' · 已选画像':''}</small></summary>
      <div className="gs-fields">
        <Field label="分析日期"><input type="date" min="1900-01-01" max={today()} value={d.asOf} onChange={e=>set({asOf:e.target.value})}/></Field>
        <Field label="金额币种"><select value={d.currency} onChange={e=>set({currency:e.target.value})}>{currencies.map(c=><option key={c}>{c}</option>)}</select></Field>
        {extra.map(v=>field(v as string[]))}
        {d.kind==='winback'&&<Field label="店铺名称（用于文案）"><input maxLength={100} value={d.product} onChange={e=>set({product:e.target.value})}/></Field>}
        {!!sources.length&&<Field label="会员画像（可选）"><select value={d.profile?.id||''} onChange={e=>set({profile:sources.find(s=>s.version.id===e.target.value)?.version||null,tag:''})}>
          <option value="">不限画像</option>{sources.map((s,i)=><option key={s.version.id} value={s.version.id}>{sourceName(s.name)} · 第 {sources.length-i} 批</option>)}
        </select></Field>}
        {profile&&<Field label="会员标签"><select value={d.tag} onChange={e=>set({tag:e.target.value})}>
          <option value="">全部会员</option>{tags.map(t=><option key={t.id} value={t.id}>{t.label}</option>)}
        </select></Field>}
      </div>
      {launch&&<p>两期数据请使用相同的指标和时长，例如上周和本周的商品搜索次数。</p>}
      {profile&&!launch&&<p>只纳入与该画像中会员 ID 一致的人，广告汇总数据不受影响。</p>}
    </details>
  </>;
}
