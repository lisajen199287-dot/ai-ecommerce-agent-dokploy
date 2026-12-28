import {useEffect,useRef,useState} from 'react';
import {command,localRequest,mergePages,type Page} from '../local-api';
import {definitionKey,sameVersion,storedPolicyVersion,type PolicyRead} from '../local-policies';
import {activationControls,activationNames,confirmedInternalExecution,type ActionProposal,type ActionReview,type ActionExecution,type ActivationSetup,type ActivationDetail,type ActivationSummary} from '../local-policy-actions';

type Props={workspace:string;token:string;read:PolicyRead;disabled:boolean;perform:(action:()=>Promise<void>)=>Promise<boolean>;changed:(head:PolicyRead['head'])=>void};
export function LocalPolicyActivation(p:Props){
  const [setup,setSetup]=useState<ActivationSetup|null>(null),[detail,setDetail]=useState<ActivationDetail|null>(null),[items,setItems]=useState<ActivationSummary[]>([]),[cursor,setCursor]=useState<string|null>(null);
  const [reason,setReason]=useState(''),[error,setError]=useState(''),[message,setMessage]=useState(''),[evidence,setEvidence]=useState<{head_before:PolicyRead['head'];head_after:PolicyRead['head']}|null>(null),[tick,setTick]=useState(Date.now());
  const resultHeading=useRef<HTMLHeadingElement>(null);
  const live=useRef(true),pending=useRef<{fingerprint:string;key:string}|null>(null);
  const base='/v1/workspaces/'+p.workspace,local='/local/workspaces/'+p.workspace+'/policy-actions',storage='aiec-policy-proposal:'+p.workspace+':'+p.read.head.policy_id;
  const refresh=async(more=false)=>{
    const context=await localRequest<ActivationSetup>(local+'/setup',p.token);if(live.current)setSetup(context);
    if(!context.capabilities['policy.read']){if(live.current){setItems([]);setCursor(null);}return;}
    const page=await localRequest<Page<ActivationSummary>>(local+'?policy_id='+p.read.head.policy_id+'&limit=20'+(more&&cursor?'&cursor='+encodeURIComponent(cursor):''),p.token);
    if(live.current){setSetup(context);setItems(old=>more?mergePages(old,page.items,x=>x.version.id):page.items);setCursor(page.page.next_cursor);}
  };
  const open=async(id:string)=>{const value=await localRequest<ActivationDetail>(local+'/'+id,p.token);if(value.proposal.target.external_id!==p.read.head.policy_id)throw new Error('提案所属规则不同，原查看内容保留。');if(live.current){setDetail(value);setEvidence(null);setTick(Date.now());try{sessionStorage.setItem(storage,JSON.stringify(value.proposal.version));}catch{}}return value;};
  useEffect(()=>{live.current=true;void refresh().catch(e=>{if(live.current)setError(e.message);});void(async()=>{try{const ref=storedPolicyVersion(sessionStorage.getItem(storage));if(!ref)return;const value=await localRequest<ActivationDetail>(local+'/'+ref.id,p.token);if(!sameVersion(value.proposal.version,ref))throw new Error('保存的启用提案版本不同，请从历史重新查看。');if(live.current&&sameVersion(value.proposal.payload.candidate_version,p.read.definition.version))setDetail(value);}catch(e){if(live.current)setError(e instanceof Error?e.message:'启用提案未恢复。');}})();return()=>{live.current=false;};},[]);
  useEffect(()=>{resultHeading.current?.focus();resultHeading.current?.scrollIntoView({block:'start'});},[detail?.proposal.version.id]);
  useEffect(()=>{if(detail?.state!=='approved')return;const timer=setInterval(()=>setTick(Date.now()),1000);return()=>clearInterval(timer);},[detail?.review?.id,detail?.state]);
  const send=async<T,>(path:string,body:unknown)=>{const fingerprint=path+definitionKey(body);if(pending.current?.fingerprint!==fingerprint)pending.current={fingerprint,key:crypto.randomUUID()};const result=await command<T>(path,p.token,body,'POST',pending.current.key);pending.current=null;return result;};
  const act=(action:()=>Promise<void>)=>void p.perform(async()=>{setError('');setMessage('');try{await action();}catch(e){if(live.current)setError(e instanceof Error?e.message:'操作未完成，提案和原设置保留。');try{await refresh();if(detail)await open(detail.proposal.version.id);}catch{}}});
  const prepare=async()=>{
    if(!reason.trim())throw new Error('请填写本机启用原因。');
    const proposal=await send<ActionProposal>(base+'/business-policies/'+p.read.head.policy_id+':prepare-activation',{candidate_version:p.read.definition.version,expected_head_version:p.read.head.version,reason:reason.trim(),purpose:'analytics'});
    if(!live.current)return;await open(proposal.version.id);await refresh();setMessage('启用提案已准备，规则尚未切换。请先核对试算与前后版本。');
  };
  const review=async(decision:'approved'|'rejected')=>{if(!detail)return;await send<ActionReview>(base+'/actions/'+detail.proposal.version.id+'/reviews',{proposal_version:detail.proposal.version,payload_sha256:detail.proposal.payload_sha256,decision});if(live.current){await open(detail.proposal.version.id);await refresh();setMessage(decision==='approved'?'本机复核记录已保存，尚未执行。':'本机复核已拒绝，规则保持原设置。');}};
  const execute=async()=>{if(!detail?.review)return;const result=await send<ActionExecution>(base+'/actions/'+detail.proposal.version.id+'/executions',{proposal_version:detail.proposal.version,payload_sha256:detail.proposal.payload_sha256,review_id:detail.review.id});if(!live.current)return;const current=await open(detail.proposal.version.id);if(confirmedInternalExecution(result)){p.changed(current.head);setMessage('应用内回执已确认，本机规则启用完成。数据用途仍单独核验。');}else setMessage('执行结果尚需核对，请查看回执。');await refresh();};
  const controls=activationControls(setup,detail,tick),alreadyActive=!!p.read.head.active_definition_version&&sameVersion(p.read.definition.version,p.read.head.active_definition_version);
  return <section className="local-policy-activation" aria-label="本机规则启用">
    <h4>本机测试启用</h4><p>先试算并核对质量，再准备提案、复核和执行。此处只切换应用内规则，不授予business数据用途或真实渠道权限。</p>
    <ol className="local-activation-steps"><li>准备固定提案</li><li>核对后复核</li><li>执行并读取回执</li></ol>
    <p>{setup?`当前本机能力：${setup.capabilities['policy.prepare']?'可准备':'不可准备'}、${setup.capabilities['policy.review']?'可复核':'不可复核'}、${setup.capabilities['policy.execute']?'可执行':'不可执行'}。`:'当前本机能力尚未取得，操作暂不可用。'}</p>
    <label className="form-field">本机启用原因<textarea value={reason} rows={3} maxLength={2000} disabled={p.disabled} onChange={e=>setReason(e.target.value)}/></label>
    <div className="local-policy-actions"><button className="button secondary" disabled={p.disabled||!controls.prepare||!reason.trim()||alreadyActive} onClick={()=>act(prepare)}>{alreadyActive?'此定义已在本机启用':`为版本${p.read.definition.version.revision}准备启用提案`}</button><button className="button quiet" disabled={p.disabled} onClick={()=>act(async()=>{await refresh();if(detail){const v=await open(detail.proposal.version.id);p.changed(v.head);}})}>刷新启用状态</button></div>
    {detail&&<div className="local-activation-proposal"><h4 tabIndex={-1} ref={resultHeading}>固定提案：{detail.candidate.name} · 版本{detail.candidate.version.revision}</h4><p>{detail.reason}</p><dl><div><dt>启用前</dt><dd>{detail.proposal.payload.previous_version?`定义版本${detail.proposal.payload.previous_version.revision} · ${detail.proposal.payload.previous_version.sha256.slice(0,12)}`:'尚未启用定义'}</dd></div><div><dt>拟启用</dt><dd>定义版本{detail.proposal.payload.candidate_version.revision} · {detail.proposal.payload.candidate_version.sha256.slice(0,12)}</dd></div><div><dt>固定试算</dt><dd>输入{detail.sample.input_count.value??'未知'}条，输出{detail.sample.accepted_count.value??'未知'}条，保留核对{detail.sample.rejected_count.value??'未知'}条 · {detail.sample.version.sha256.slice(0,12)}</dd></div></dl>
      <p><strong>{controls.expired&&detail.state==='approved'?'复核已过期':activationNames[detail.state]||'状态待核对'}</strong>{detail.issue?'；'+detail.issue:''}</p>
      {detail.review&&<p>本机复核有效至{new Date(detail.review.expires_at).toLocaleString()}。这不是独立人工评审或正式阶段批准。</p>}
      <div className="local-policy-actions"><button className="button secondary" disabled={p.disabled||!controls.approve} onClick={()=>act(()=>review('approved'))}>复核通过此提案</button><button className="button secondary" disabled={p.disabled||!controls.reject} onClick={()=>act(()=>review('rejected'))}>拒绝此提案</button><button className="button primary" disabled={p.disabled||!controls.execute} onClick={()=>act(execute)}>确认在本机启用此规则</button></div>
      {detail.execution&&<div><p>执行回执：{confirmedInternalExecution(detail.execution)?'应用内已确认':'仍需核对'} · {detail.execution.id.slice(0,8)}</p><button className="button secondary" disabled={p.disabled} onClick={()=>act(async()=>{const id=detail.execution?.receipts[0]?.evidence.id;if(!id)throw new Error('没有可读取的执行依据。');const value=await localRequest<{head_before:PolicyRead['head'];head_after:PolicyRead['head']}>(local+'/evidence/'+id,p.token);if(live.current)setEvidence(value);})}>查看本机执行依据</button>{evidence&&<p>控制头修订{evidence.head_before.version.revision} → {evidence.head_after.version.revision}；已启用定义版本{evidence.head_after.active_definition_version?.revision}，最新草稿版本{evidence.head_after.latest_definition_version.revision}。这是固定历史回执，当前头需刷新核对。</p>}</div>}
    </div>}
    <details><summary>此规则的启用历史</summary>{items.length?items.map(item=><button className="button quiet" key={item.version.id} disabled={p.disabled} onClick={()=>act(async()=>{await open(item.version.id);})}>候选版本{item.candidate_version.revision} · {activationNames[item.state]||'待核对'} · {new Date(item.created_at).toLocaleString()}</button>):<p>尚无启用提案。</p>}{cursor&&<button className="button secondary" disabled={p.disabled} onClick={()=>act(()=>refresh(true))}>加载更早启用提案</button>}</details>
    {message&&<p role="status">{message}</p>}{error&&<p role="alert" className="field-error">{error}</p>}
  </section>;
}
