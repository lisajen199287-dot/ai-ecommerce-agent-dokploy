"""Timing decisions over fixed candidate states; no transfer is executed."""
from .store import Failure

WARNING='按同一固定原话的复杂问题、购买候选、情绪轨迹和本机处理进展决定待复核时机；不是已校准效果或实际转接。未知不当中性，购买跟进不直接等于转人工。'
EMOTIONS={'happy','satisfied','neutral','dissatisfied','angry','mixed','unknown'}
COMPLEX={'suggest_handoff','review_handoff','no_trigger_observed','review_existing_human_or_closed_case'}

def decide(complexity,human,urgency,purchase_followup,emotion,consumer_turns,ownership,lifecycle,minimum_turns=2,escalate_negative=True,negative_conflict=False):
 if ownership not in ['assistant','pending','transfer_requested','transfer_failed','human'] or lifecycle not in ['new','active','closing','closed'] or complexity not in COMPLEX or human not in ['affirmed','negated','absent'] or urgency not in ['affirmed','negated','absent'] or type(purchase_followup) is not bool or emotion not in EMOTIONS or type(consumer_turns) is not int or not 1<=consumer_turns<=100 or type(minimum_turns) is not int or not 1<=minimum_turns<=20 or type(escalate_negative) is not bool or type(negative_conflict) is not bool:raise Failure(422,'转接时机的候选、进展或阈值不完整；未补造未知。')
 original_emotion=emotion
 if negative_conflict:emotion='unknown'
 reasons=[];negative=emotion in ['angry','dissatisfied'];unknown=emotion in ['unknown','mixed']
 if ownership!='assistant' or lifecycle=='closed':decision='not_required';reasons.append('固定会话已有人工接续流程或已关闭，本次不再次安排转接；不据此确认问题已解决。')
 elif human=='affirmed':decision='now';reasons.append('最新公开顾客原话明确要求人工，当前建议立即核对接续，不等待额外购买或情绪信号。')
 elif human=='negated':
  decision='unknown' if complexity in ['suggest_handoff','review_handoff'] and (negative or urgency=='affirmed') else 'later' if purchase_followup else 'not_required';reasons.append('最新原话明确否定人工请求；保留异常或情绪分歧供核对，未以更早请求覆盖当前意思。')
 elif urgency=='affirmed' and complexity=='suggest_handoff':decision='now';reasons.append('最新原话紧急线索与复杂问题建议一致，当前应优先核对人工接续。')
 elif escalate_negative and complexity=='review_handoff' and negative and consumer_turns>=minimum_turns:decision='now';reasons.append('固定进展达到所选顾客轮数阈值，复杂问题与负面情绪候选并存，建议现在人工核对，避免继续拖延。')
 elif purchase_followup and complexity=='no_trigger_observed':decision='later';reasons.append('当前仅有待核对购买跟进，先确认需求和安排跟进，未把购买意向直接当成立即转人工。')
 elif complexity in ['suggest_handoff','review_handoff']:decision='unknown';reasons.append('存在复杂问题候选，但当前依据尚不足以确定立即或延后时机，需核对原文和进展。')
 elif purchase_followup:decision='later';reasons.append('购买候选可先核对跟进，当前未观察到要求立即转人工的明确依据。')
 elif unknown:decision='unknown';reasons.append('最新情绪为未知或混合候选，未当中性或无风险来确定转接时机。')
 else:decision='not_required';reasons.append('当前固定范围没有观察到必须转接的触发，按本策略继续观察；后续消息需重新核对。')
 if negative_conflict:reasons.append('原话否定与负面模型候选有冲突，时机判断保留未知，不把冲突当已确认负面。')
 if unknown:reasons.append('情绪候选未知或混合；不妨碍保留明确人工请求，也不证明真实情绪。')
 return dict(decision=decision,reasons=reasons,factors=dict(complexity=complexity,human_literal=human,urgency_literal=urgency,purchase_followup=purchase_followup,latest_emotion_candidate=original_emotion,effective_emotion_for_timing=emotion,model_literal_conflict=negative_conflict,consumer_turns=consumer_turns,minimum_consumer_turns=minimum_turns,escalate_negative_review=escalate_negative,ownership=ownership,lifecycle=lifecycle),review_required=True,automatic_handoff=False,new_neural_inference=False,warning=WARNING)
