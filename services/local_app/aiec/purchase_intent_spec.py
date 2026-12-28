"""Source-bound purchase cues combined with original model candidates."""
import re
from .store import Failure
from .complex_issue_spec import QUOTES,position

WARNING='仅为固定原话及原044/045模型候选的本机跟进建议；不确认真实消费者身份、购买承诺或营销许可，不自动联系客户或转接。画像缺失不当低意向，模型效果留后续项目。'
DEFAULT_TERMS=['want to buy','like to buy','ready to order','place an order','购买','下单']
NEGATIVE=re.compile(r"\b(?:(?:do not|don['’]t|no longer) (?:want |plan )?(?:to )?(?:buy|order|purchase)|not ready to (?:buy|order)|not (?:buying|ordering)|(?:won['’]t|will not) (?:buy|order|purchase)|not going to (?:buy|order|purchase))\b|(?:不|不想|不要|不会|不再|不打算|没打算|不准备|暂不)(?:购买|买|下单)",re.I)
HISTORICAL=re.compile(r'\b(?:already (?:bought|ordered|purchased)|(?:bought|ordered|purchased) (?:yesterday|last)|used to buy)\b|已经买|已购买|已经下单|上次购买|曾经买',re.I)
CONDITIONAL=re.compile(r'\b(?:if|maybe|might|hypothetically|considering)\b|如果|假如|也许|考虑购买',re.I)

def terms(value):
 if not isinstance(value,list) or not 1<=len(value)<=30 or any(not isinstance(x,str) or not 2<=len(x.strip())<=80 or x!=x.strip() or any(0xd800<=ord(c)<=0xdfff for c in x) for x in value) or len(set(value))!=len(value):raise Failure(422,'购买词面规则需1至30条不同的2至80字符完整短语。')
 return value

def assess(messages,model_labels,frames,rule_terms):
 terms(rule_terms)
 if not isinstance(messages,list) or not 1<=len(messages)<=1000:raise Failure(422,'需有界完整原消息。')
 public=[m for m in messages if m['visibility']=='public'];latest=next((m for m in reversed(public) if m['sender']=='consumer'),None)
 if latest is None or not isinstance(latest['text'],str) or not latest['text'] or len(public)>100 or sum(len(x['text'].encode()) for x in public)>65536:raise Failure(422,'需完整公开顾客原话，最多100条/64KiB。')
 if not isinstance(model_labels,list) or not model_labels or any(x not in ['query','consultation','purchase','complaint','suggestion','unknown'] for x in model_labels):raise Failure(422,'需原模型意图候选，不补造购买分类。')
 text=latest['text'];mask=list(text);quoted=[]
 for m in QUOTES.finditer(text):quoted.append(position(text,m.start(),m.end()));mask[m.start():m.end()]=[' ']*(m.end()-m.start())
 visible=''.join(mask);signals=[]
 for term in rule_terms:
  pattern=(r'(?<!\w)'+re.escape(term)+r'(?!\w)') if term.isascii() else re.escape(term)
  for m in re.finditer(pattern,visible,re.I):signals.append(dict(kind='purchase_phrase',phrase=term,text=text[m.start():m.end()],message_id=latest['id'],position=position(text,m.start(),m.end())))
 exclusions=[]
 for kind,pattern in [('negated',NEGATIVE),('historical',HISTORICAL),('conditional',CONDITIONAL)]:
  for m in pattern.finditer(visible):exclusions.append(dict(kind=kind,text=text[m.start():m.end()],message_id=latest['id'],position=position(text,m.start(),m.end())))
 if len(signals)+len(exclusions)>100:raise Failure(413,'完整购买信号超过100项，未截取。')
 purchase='purchase' in model_labels;negative=any(x['kind']=='negated' for x in exclusions);uncertain=bool(exclusions);clarify=any(x['candidate'] and x['kind'] in ['changed_constraint','missing_information','ellipsis'] for x in frames)
 if negative:label='no_current_purchase_trigger';follow=False;reason='最新顾客原话明确否定当前购买；保留模型候选冲突，不沿用更早信号。'
 elif uncertain:label='review_conditional_or_historical_purchase';follow=False;reason='词面购买信号伴随条件或历史表述，需先核对当前购买意愿。'
 elif quoted and not signals:label='review_quoted_model_conflict';follow=False;reason='购买候选仅有引用或转述依据，先核对是否为顾客当前意愿。'
 elif signals and purchase and not clarify:label='priority_follow_up_candidate';follow=True;reason='最新公开原话的直接购买短语与原模型购买候选一致，建议人工优先核对。'
 elif signals or purchase:label='review_purchase_signal';follow=True;reason='词面与模型候选不一致或存在语义缺口，建议人工核对，不称高购买概率。'
 else:label='unknown_purchase_intent' if model_labels==['unknown'] else 'no_purchase_trigger_observed';follow=False;reason='当前固定范围未观察到可核对的购买触发；未知和未触发不代表低意向。'
 return dict(label=label,follow_up_candidate=follow,latest_message_id=latest['id'],latest_quote=text,literal_signals=signals,qualifiers=exclusions,excluded_quote_ranges=quoted,excluded_message_ids=[m['id'] for m in messages if m['id']!=latest['id']],upstream_model_labels=model_labels,semantic_clarification_required=clarify,reasons=[reason],confidence_state='uncalibrated_unknown',review_required=True,new_neural_inference=False,actual_contact=False,warning=WARNING)
