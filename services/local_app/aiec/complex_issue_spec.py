"""Source-visible escalation cues, not probabilities, verified feelings or a transfer."""
import re
from .store import Failure

WARNING='仅按固定原话、语义/情绪候选及明确范围的历史记录生成待核对建议；不确认真实情绪、消费者历史或问题已解决，不改变处理权或实际转接。模型效果与性能留待独立项目。'
FRAMES={'question','ellipsis','changed_constraint','missing_information'}
EMOTIONS={'happy','satisfied','neutral','dissatisfied','angry','mixed','unknown'}
QUOTES=re.compile(r'```[\s\S]*?```|`[^`\n]*`|"[^"\n]*"|“[^”\n]*”|「[^」\n]*」|『[^』\n]*』|(?<!\w)\x27[^\x27\n]+\x27(?!\w)')
PATTERNS={
 'human':(r'\b(?:speak with a person|speak to a human|talk to a human|human agent|need (?:a human|an agent)|get me (?:a human|an agent))\b|转人工|需要人工|找人工|人工客服',r'\b(?:(?:do not|don\x27t|don’t) (?:need|want) (?:a human|an agent)|no need (?:for )?(?:a )?human)\b|(?:不需要|不用|不要|无需)(?:转|找)?人工(?:客服)?'),
 'urgency':(r'\b(?:urgent|immediately|deadline)\b|紧急|马上处理',r'\b(?:(?:not|is not|isn\x27t|isn’t) (?:really )?urgent|no urgency)\b|不(?:是|太)?紧急|无需马上处理'),
 'complexity':(r'\b(?:chargeback|payment failed|damaged|broken|refund dispute|multiple issues)\b|支付失败|破损|退款争议|多个问题',r'\b(?:(?:not|is not|isn\x27t|isn’t) (?:damaged|broken)|payment did not fail)\b|没有破损|并未破损|不是退款争议|支付并未失败'),
 'negative':(r'\b(?:angry|frustrated|unacceptable|upset)\b|生气|失望|投诉',r'\b(?:not (?:really )?(?:angry|frustrated|upset)|not dissatisfied)\b|并不生气|不生气|不是投诉|没有失望')}


def position(text,start,end):return dict(start=len(text[:start].encode('utf-16-le'))//2,end=len(text[:end].encode('utf-16-le'))//2,offset_unit='utf16_code_unit')
def literal_signals(text,identifier):
    excluded=[(m.start(),m.end()) for m in QUOTES.finditer(text)];masked=list(text)
    for start,end in excluded:masked[start:end]=[' ']*(end-start)
    masked=''.join(masked);signals=[]
    for category,(positive,negative) in PATTERNS.items():
        neg=list(re.finditer(negative,masked,re.I));yes=[m for m in re.finditer(positive,masked,re.I) if not any(a.start()<=m.start() and m.end()<=a.end() for a in neg)]
        for polarity,values in [('negated',neg),('affirmed',yes)]:
            for match in values:signals.append(dict(category=category,polarity=polarity,message_id=identifier,text=text[match.start():match.end()],position=position(text,match.start(),match.end())))
    if len(signals)>100:raise Failure(413,'完整词面线索超过100项，未截取前缀。')
    signals.sort(key=lambda v:(v['position']['start'],v['position']['end'],v['category']))
    states={k:next((v['polarity'] for v in reversed(signals) if v['category']==k),'absent') for k in PATTERNS}
    return signals,states,[position(text,a,b) for a,b in excluded]


def assess(messages,frames,relations,emotion_label,history_commands):
    if not isinstance(messages,list) or not 1<=len(messages)<=1000:raise Failure(422,'需有界完整原会话消息。')
    seen=set();public=[];excluded=[]
    for row in messages:
        if not isinstance(row,dict) or set(row)!={'id','text','sender','visibility'} or not isinstance(row['id'],str) or not 1<=len(row['id'])<=200 or row['id'] in seen or row['sender'] not in ['consumer','agent','system'] or row['visibility'] not in ['public','internal'] or not isinstance(row['text'],str):raise Failure(422,'消息标识、角色、可见范围或原文无效。')
        seen.add(row['id'])
        if row['visibility']!='public':excluded.append(row['id']);continue
        if not row['text'] or '\0' in row['text'] or any(0xd800<=ord(c)<=0xdfff for c in row['text']):raise Failure(422,'公开原话为空或含无效Unicode。')
        public.append(row)
    if len(public)>100 or sum(len(m['text'].encode()) for m in public)>65536:raise Failure(413,'公开原话超过100条或64KiB，未截取。')
    latest=next((m for m in reversed(public) if m['sender']=='consumer'),None)
    if latest is None:raise Failure(422,'没有顾客公开原话，未用坐席或私有备注代替。')
    if not isinstance(frames,list) or len(frames)!=4 or any(not isinstance(f,dict) or set(f)!={'kind','candidate'} or f['kind'] not in FRAMES or type(f['candidate']) is not bool for f in frames) or {v['kind'] for v in frames}!=FRAMES:raise Failure(422,'需原045全部四个不同语义框架，不补造缺失判断。')
    if not isinstance(relations,list) or len(relations)>64 or any(not isinstance(v,dict) or v.get('kind') not in ['condition','reference'] for v in relations) or not isinstance(emotion_label,str) or emotion_label not in EMOTIONS:raise Failure(422,'语义关系或情绪候选不完整。')
    if history_commands is not None and (not isinstance(history_commands,list) or len(history_commands)>1000 or any(not isinstance(v,str) or not 1<=len(v)<=80 for v in history_commands)):raise Failure(422,'历史范围需明确且有界，缺失不补零。')
    signals,states,quoted=literal_signals(latest['text'],latest['id']);by_frame={v['kind']:v['candidate'] for v in frames};semantic=sum(by_frame[k] for k in ['ellipsis','changed_constraint','missing_information'])>=2 or any(v['kind']=='reference' and v.get('state')=='ambiguous' for v in relations);model_negative=emotion_label in ['angry','dissatisfied'];negative_conflict=model_negative and states['negative']=='negated';literal_negative=states['negative']=='affirmed';negative_state='model_literal_conflict' if negative_conflict else 'candidate' if model_negative or literal_negative else 'unknown' if emotion_label in ['unknown','mixed'] else 'not_indicated'
    requests=None if history_commands is None else history_commands.count('request_handoff');history_review=requests is not None and requests>=2;human=states['human']=='affirmed';urgency=states['urgency']=='affirmed';complexity=semantic or states['complexity']=='affirmed';negative=negative_state in ['candidate','model_literal_conflict'];label='suggest_handoff' if human or urgency and states['human']!='negated' else 'review_handoff' if urgency or complexity or negative or history_review else 'no_trigger_observed';reasons=[]
    if human:reasons.append('最新顾客公开原话出现明确人工请求词面线索；引用原位置，尚未执行转接。')
    elif states['human']=='negated':reasons.append('最新顾客原话含不需人工的明确否定，未沿用更早请求。')
    if urgency:reasons.append('最新原话出现紧急词面线索，需核对真实紧迫性及转接时机。')
    elif states['urgency']=='negated':reasons.append('最新原话明确否定紧急，不以被否定词触发。')
    if states['complexity']=='affirmed':reasons.append('最新原话含业务异常/多问题词面线索，未确认支付、商品或退款事实。')
    if semantic:reasons.append('原045存在多种语义框架候选或歧义指代，建议核对复杂性；不是已验证的问题难度。')
    if negative_conflict:reasons.append('原046负面情绪候选与原话否定存在冲突，保留冲突供复核，不确认真实情绪。')
    elif negative:reasons.append('原046负面情绪候选或最新原话负面词面线索提示人工核对；不是消费者真实情绪判定。')
    elif negative_state=='unknown':reasons.append('情绪候选未知或混合，未将其当中性或无风险。')
    if history_review:reasons.append('固定本机历史范围出现至少两次人工请求记录，解决结果及真实消费者关联仍需核验。')
    if requests is None:reasons.append('没有可用的固定转接历史，保持未知，未补造成功率或消费者历史。')
    if not reasons:reasons.append('当前固定范围没有观察到正向触发；不代表问题简单、已解决或确定无需人工。')
    return dict(label=label,latest_message_id=latest['id'],latest_quote=latest['text'],literal_signals=signals,excluded_quote_ranges=quoted,excluded_message_ids=excluded,factors=dict(human=dict(literal_state=states['human']),urgency=dict(literal_state=states['urgency']),complexity=dict(literal_state=states['complexity'],semantic_candidate=semantic),negative=dict(state=negative_state,literal_state=states['negative'],model_candidate=emotion_label),history=dict(local_request_count=requests,scope='explicitly_bound_local_records_only;not_complete_consumer_history')),reasons=reasons,review_required=True,verified_emotional_state=False,real_consumer_history_verified=False,model_quality_pass=False,actual_handoff=False,new_neural_inference=False,warning=WARNING)
