import {useState} from 'react';
import {Download,FileText,RotateCcw} from 'lucide-react';
import {downloadFile} from '../growth-service';
import {localTime} from '../member-model';
import {specs,printable,toCSV,type Result} from '../guided-strategy';

export default function StrategyReport({value,edit}:{value:Result;edit:()=>void}){
  const {input,report:r}=value;
  const [index,select]=useState(0);
  const sheet=r.tables[index];
  const spec=specs[input.kind];
  return <div className="gs-result">
    <section className="mp-panel gs-stack">
      <div className="mp-between">
        <div><h2>{r.title} · {input.product}</h2>
          <p>{input.market==='全部市场'?'':input.market}　{input.currency}　分析日 {input.asOf}　{input.example?'含示例数据':'手填或导入'}{input.profile?'　已按会员画像筛选':''}</p></div>
        <div className="mp-inline"><button className="text-button" onClick={edit}><RotateCcw size={15}/>{input.example?'返回填写':'返回修改'}</button>
          <button className="button primary" onClick={()=>downloadFile(r.title+'.html',printable(value),'text/html;charset=utf-8')}><FileText size={16}/>下载结果</button></div>
      </div>
      <div className="gs-metrics">{r.metrics.map(([k,v])=><div key={k}><span>{k}</span><strong>{v}</strong></div>)}</div>
      <div className="gs-advice">{r.actions.map(([title,content],i)=><div key={title}><b><span>{i+1}</span>{title}</b><p>{content}</p></div>)}</div>
      <small>本地规则测算，未投放广告、发券或联系会员。</small>
    </section>
    <section className="mp-panel gs-stack">
      <div className="mp-between">
        <div className="gs-pills">{r.tables.map((s,i)=><button key={s.name} aria-pressed={i===index} onClick={()=>select(i)}>{s.name} · {s.rows.length}</button>)}</div>
        <button className="text-button" disabled={!sheet.rows.length} onClick={()=>downloadFile(sheet.name+'.csv',toCSV(sheet))}><Download size={15}/>下载当前明细</button>
      </div>
      {sheet.rows.length?<div className="gs-scroll" key={sheet.name}><table className="gs-table"><thead><tr>
        {sheet.columns.map(c=><th key={c}>{c}</th>)}</tr></thead>
        <tbody>{sheet.rows.map((row,n)=><tr key={n}>{row.map((v,i)=><td key={i} className={sheet.columns[i]==='文案草稿'?'gs-copy':''}>{v}</td>)}</tr>)}</tbody>
      </table></div>:<p>本次没有符合条件的记录。可查看排除原因或调整输入后重算。</p>}
      <details className="gs-scope"><summary>查看设置与计算依据</summary>
        <p>生成于 {localTime(value.created_at)}。{spec.fields.filter(([key])=>input.params[key]).map(([key,label])=>label+' '+input.params[key]).join('　')}</p>
        {r.notes.map(n=><p key={n}>{n}</p>)}
      </details>

    </section>
  </div>;
}
