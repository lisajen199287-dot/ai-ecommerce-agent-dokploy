import { useState } from 'react';
import { ArrowRight, BadgeCheck, Download, FileWarning, Plus } from 'lucide-react';
import { cleanedCsv, summarize, valueOf, issueAdvice, locateRecord, type FilePart } from '../integration-model';
import type { CustomerResult } from '../integration-service';
import { download } from './IntegrationConnector';

type View = 'users' | 'edits' | 'issues';
export function IntegrationResults({result, parts, workspace, onNew}: {result:CustomerResult;parts:FilePart[];workspace:string;onNew:()=>void}) {
  const {snapshot, quality:q} = result;
  const fields = snapshot.fields;
  const {entries,accepted,formatted,filled} = summarize(q, fields);
  const [view, setView] = useState<View>(accepted.length ? 'users' : 'issues');
  const [page, setPage] = useState(0);
  const visible = view==='users' ? accepted : view==='issues' ? entries.filter(e=>e.row.disposition==='rejected') : entries.filter(e=>e.row.disposition==='merged' || e.row.disposition==='retained' && e.changes.length);
  const valid = !!accepted.length && snapshot.state !== 'quarantined' && accepted.length === q.output_count;
  const payload = new URLSearchParams({run:'local',workspace,source:snapshot.version.id});
  const tabs:[View,string][] = [['users','标准化数据'],['edits','处理明细'],['issues','待核对 ' + q.rejected_count]];
  const stats = [['导入记录',q.input_count,'条'],['合并重复',q.merged_count,'条'],['统一格式',formatted,'处'],['填补空值',filled,'处']];
  const perPage = 10;
  return <>
    <div className="di-line di-result">
      <div className="di-title">
        {valid ? <BadgeCheck size={30}/> : <FileWarning size={30}/>}
        <div><h2>{valid ? '标准化完成，得到 ' + q.output_count + ' 条可用记录' : '暂无可用记录，请检查原始数据'}</h2>
          <p>{q.source_snapshots?.map(s=>s.name).join('、') || snapshot.name}{q.rejected_count ? ' · '+q.rejected_count+' 条待核对，已从可用数据中排除' : ' · 已保存，可从导入记录重新打开'}</p></div>
      </div>
      {valid && <a className="button primary" href={'#/ads/profiles?'+payload}>用于用户画像建模<ArrowRight size={15}/></a>}
    </div>
    <div className="di-stats">{stats.map(([k,v,u])=><div key={k}><span>{k}</span><strong>{v}<small>{u}</small></strong></div>)}</div>
    <div className="di-line">
      <div className="di-switch">{tabs.map(([id,label])=><button key={id} aria-pressed={view===id} onClick={()=>{setView(id);setPage(0);}}>{label}</button>)}</div>
      <div className="di-actions">
        {view==='issues' && visible.length>0 ?
          <button className="text-button" onClick={()=>download(cleanedCsv(fields, visible.map(e=>e.row.before)), '待核对用户数据.csv')}><Download size={15}/>导出待核对数据</button> :
          valid && <button className="text-button"  onClick={()=>download(cleanedCsv(fields, accepted.map(e=>e.row.after)), '标准化用户数据.csv')}><Download size={15}/>导出 CSV</button>}
        <button className="text-button" onClick={onNew}><Plus size={15}/>再次导入</button>
      </div>
    </div>
    {!visible.length ? <div className="di-empty">{view==='issues'?'没有缺少标识或资料冲突的记录。':view==='edits'?'本批数据无需调整。':'没有通过检查的记录。'}</div> :
    <div className="di-scroll">
      <table><thead><tr><th>原记录</th>{view==='users'?fields.map(f=><th key={f.id}>{f.label}</th>):<><th>{view==='issues'?'原始资料':'处理结果'}</th><th>{view==='issues'?'原因和修改建议':'处理前 → 处理后'}</th></>}</tr></thead>
        <tbody>{visible.slice(page*perPage,(page+1)*perPage).map(({row,index,changes})=>{
          const issue=row.disposition==='rejected', merged=row.disposition==='merged';
          return <tr key={index}><td>{locateRecord(index,parts)}</td>
            {view==='users' ? fields.map(f=><td key={f.id}>{valueOf(row.after,f.id)||'—'}</td>) : <>
              <td>{issue ? <div className="di-source-values">{fields.map(f=>
                <span key={f.id}>{f.label} <strong>{valueOf(row.before,f.id)||'（空）'}</strong></span>)}</div> : merged?'已去重':changes.every(c=>c.fill)?'已填充':changes.some(c=>c.fill)?'已统一并填充':'已统一格式'}</td>
              <td>{issue ? issueAdvice(row.reasons) : <>
                {merged && <div>同一用户的资料完全一致，仅保留一条。</div>}
                {changes.map((c,i)=><div key={i}>{c.text}</div>)}
              </>}</td>
            </>}
          </tr>;
        })}</tbody>
      </table>
    </div>}
    {view==='issues' && !!visible.length && <p className="di-note">请在原文件中按记录序号修改，再导入完整文件。待核对数据不参与用户画像。</p>}
    {visible.length>perPage && <div className="di-actions di-pager">
      <button className="button secondary" disabled={!page} onClick={()=>setPage(page-1)}>上一页</button>
      {page+1} / {Math.ceil(visible.length/perPage)}
      <button className="button secondary" disabled={(page+1)*perPage>=visible.length} onClick={()=>setPage(page+1)}>下一页</button>
    </div>}
  </>;
}
