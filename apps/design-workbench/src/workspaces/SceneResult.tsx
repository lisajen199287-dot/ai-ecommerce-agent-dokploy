import {useState} from 'react';
import {CheckCircle2,ChevronRight,Download,Inbox,Send} from 'lucide-react';
import {Modal} from '../components/Shared';
import {csvText} from '../growth-model';
import {downloadFile} from '../growth-service';
import {localTime} from '../member-model';
import {scenarioDeliveryState} from '../local-scenarios';
import {explanation,momentText,contextName,showCountry,zones,type Row} from '../scene-model';
import type {Notice,Preview} from '../scene-service';
import {AdCard} from './SceneEditor';

type Control=(item:Notice,action:'cancel'|'query')=>void;
const nameOf=(r:Row)=>r.identity?.join(' / ')||r.raw_identity.join(' / ')||'未识别会员';
const stateOf=(n:Notice)=>n.state==='acknowledged'?'测试收件箱已收到':n.state==='queued'?'等待试推':n.state==='cancelled'?'已取消':scenarioDeliveryState(n.state);
const where=(row:Row)=>[showCountry(row.event.country),row.event.place].filter(Boolean).join(' · ');
const stop=(row:Row)=>['paid','opt_out','removed_cart'].includes(row.event.context||'');
export function Receipts({notices,control}:{notices:Notice[];control:Control}){
  return <div className="sc-list">{notices.map(n=><div key={n.id} className="sc-item"><div className="mp-between">
    <div><strong>{n.identity.join(' / ')}</strong>　<span className={'sc-status '+(n.state==='acknowledged'?'ok':'')}>{stateOf(n)}</span></div>
    {n.state==='acknowledged'?<small>{localTime(n.acknowledged_at)}</small>:n.state==='queued'?<small>计划于 {localTime(n.scheduled_at||n.created_at)}</small>:<small>{localTime(n.created_at)}</small>}
  </div>
    <details className="sc-details"><summary>{n.payload.headline}</summary>
      <p>{n.payload.body}</p>{n.receipt?.receipt_id&&<small>回执编号 {n.receipt.receipt_id}</small>}</details>
    {['queued','blocked'].includes(n.state)&&!n.attempts.length&&<button className="text-button" onClick={()=>control(n,'cancel')}>取消这条试推</button>}
    {['unknown','not_received','failed','blocked'].includes(n.state)&&<button className="text-button" onClick={()=>control(n,'query')}>查询上次接收结果</button>}
  </div>)}</div>;
}
type ResultProps={preview:Preview;notices:Notice[];back:()=>void;fresh:string;inbox:string;send:()=>void;control:Control;history:boolean};
export function SceneResult({preview,notices,back,fresh,inbox,send,control,history}:ResultProps){
  const [asking,ask]=useState(false),[focus,filter]=useState<'match'|'other'|'all'>(preview.value.matched_count?'match':'other');
  const {value,rule,report}=preview,def=rule.definition;
  const zone=def.timezone,rows=report.rows;
  const accepted=rows.filter(r=>r.disposition==='matched'),excluded=rows.length-accepted.length;
  const waiting=accepted.filter(r=>r.insight?.scheduled_at&&Date.parse(r.insight.scheduled_at)>Date.parse(report.observed_at)).length;
  const sent=notices.filter(n=>n.state==='acknowledged').length;
  const byEvent=new Map(notices.map(n=>[n.event_key,n]));
  const expiredAt=(r:Row)=>!!r.insight?.expires_at&&Date.parse(r.insight.expires_at)<=Date.now();
  const expired=accepted.some(expiredAt);
  const people=new Set(rows.map(nameOf)).size;
  const display=rows.filter(r=>focus==='all'||(focus==='match')===(r.disposition==='matched'));
  const allow=!!accepted.length&&!expired&&!!rule.current&&value.transport_capability.available&&value.transport_capability.channel==='local_receiver';
  function timing(r:Row){
    const notice=byEvent.get(r.event_key);
    if(notice)return stateOf(notice);
    if(r.disposition!=='matched')return '未触发';
    if(expiredAt(r))return '已过期';
    if(!rule.current)return '场景已更新';
    return r.insight?.scheduled_at&&Date.parse(r.insight.scheduled_at)>Date.now()?momentText(r.insight.scheduled_at,zone):'确认后试推';
  }
  const exportList=()=>{
    const data=rows.map(r=>[r.event_id,nameOf(r),r.event.occurred_at||'',where(r),contextName(r.event.context),r.event.product_id||'',
      r.insight?.tags.join('、')||'',r.disposition==='matched'?'符合条件':'不推送',explanation(r,def),r.disposition==='matched'?r.insight?.scheduled_at||'':'',
      byEvent.has(r.event_key)?stateOf(byEvent.get(r.event_key)!):'未试推']);
    downloadFile('场景化定向-测试明细.csv','\ufeff'+csvText([['事件编号','会员ID','发生时间','所在地区','情境','商品编号','会员标签','判断','原因或预判需求','预计推送时间','测试收件箱'],...data],true));
  };
  return <div className="sc-columns">
    <section className="mp-panel sc-stack">
      <div className="mp-between"><div><h2>{rule.name}</h2>
        <p>{localTime(report.observed_at)} 预览 · {people} 位会员 · {report.input_count} 条行为{report.duplicate_events?'，合并重复 '+report.duplicate_events+' 条':''}</p></div>
        <button className="text-button" onClick={exportList}><Download size={15}/>下载明细</button></div>
      <div className="sc-highlight"><strong>{accepted.length?'符合条件的会员共 '+accepted.length+' 人':'本次没有符合条件的会员'}</strong>
        <p>{notices.length?'本机收到 '+sent+' 条，等待试推 '+notices.filter(n=>n.state==='queued').length+' 条，已取消 '+notices.filter(n=>n.state==='cancelled').length+' 条。':accepted.length?'按预览时的状态，'+(accepted.length-waiting)+' 人可以立即试推，'+waiting+' 人需等待。':'查看下方原因，调整条件或补充行为后再次预览。'}</p></div>
      <div className="sc-filters">{([['match','符合条件',accepted.length],['other','未触发',excluded],['all','全部行为',rows.length]] as const).map(([id,label,total])=>
        <button key={id} aria-pressed={focus===id} onClick={()=>filter(id)}>{label} {total} {id==='match'?'人':'条'}</button>)}</div>
      <div className="sc-list">
        {!display.length&&<p>没有这类记录。</p>}
        {display.map(row=><details key={row.event_key} className="sc-item sc-person">
          <summary><div className="mp-between"><div><strong>{nameOf(row)}</strong>　{contextName(row.event.context)}</div>
            <span className={'sc-status '+(row.disposition==='matched'&&(!byEvent.has(row.event_key)||byEvent.get(row.event_key)?.state==='acknowledged')?'ok':'')}>{timing(row)}</span></div>
            <p>{explanation(row,def)}</p><ChevronRight size={17}/></summary>
          <div className="sc-facts">
            <p>发生于 {momentText(row.event.occurred_at,zone)}（{zones[zone]}） · {where(row)} · 商品 {row.event.product_id||'未知'}</p>
            <p>会员标签　{row.insight?.tags.join('、')||'暂无可用标签'}</p>
            {row.disposition==='matched'&&row.insight?.expires_at&&<p>提醒有效至 {momentText(row.insight.expires_at,zone)}（{zones[zone]}）</p>}
            {row.disposition==='matched'&&<p>本次判断结合了会员画像和当前行为。需求由场景规则推测，需通过实际转化验证。</p>}
            {stop(row)&&<p>此记录用于停止提醒，不会触发新广告。</p>}
            <small>事件编号 {row.event_id}</small>
          </div>
        </details>)}
      </div>
      <div className="mp-between sc-actions"><button className="text-button" onClick={back}>{history?'返回测试记录':'修改行为或广告'}</button>
        <a href={fresh} className="text-button">新建场景</a></div>
    </section>
    <aside className="mp-panel sc-stack sc-summary">
      <h2>{notices.length?<><CheckCircle2 size={18}/>试推进度</>:'推送预览'}</h2>
      <AdCard headline={value.payload.headline} body={value.payload.body}/>
      {!!notices.length?<><strong>本机已收到 {sent} / {notices.length} 条</strong><Receipts notices={notices} control={control}/>
        <a className="text-button" href={inbox}><Inbox size={15}/>查看全部测试回执</a></>
      :<> {allow&&<button className="button primary" onClick={()=>ask(true)}><Send size={16}/>试推到本机收件箱（{accepted.length} 人）</button>}
        <p>{!accepted.length?'没有可推送对象。':!rule.current?'该场景已更新，请用新版重新预览。':expired?'预览中的行为已经过期，请重新测试。':
          !value.transport_capability.available?'本机收件箱未启动，可下载明细并核对内容。':'确认后才会安排试推。只发送到本机测试收件箱，不会向会员或广告平台发送。'}</p></>}
      <small>按{zones[zone]}判断推送时段。试推前会再次检查时效和提醒间隔。</small>
    </aside>
    {asking&&<Modal title="确认本机试推" onClose={()=>ask(false)}><div className="sc-stack">
      <strong>将为 {accepted.length} 位虚拟会员安排广告提醒</strong>
      <p>按本次提交的行为和画像测试，后续导入的行为不会改变这批记录。可以在测试收件箱取消等待中的提醒。</p>
      <div className="sc-list">{accepted.map(row=><div className="mp-between sc-item" key={row.event_key}><b>{nameOf(row)}</b><span>{timing(row)}</span></div>)}</div>
      <AdCard headline={def.headline} body={def.body}/>
      <div className="mp-actions"><button className="button secondary" onClick={()=>ask(false)}>取消</button>
        <button className="button primary" onClick={()=>{ask(false);send();}}>确认试推</button></div>
    </div></Modal>}
  </div>;
}
