"""Fixed five emotion hypotheses and full public prefixes; not business probabilities."""
import json
try:from .intent_spec import VERSIONS,CUTOFF
except ImportError:from intent_spec import VERSIONS,CUTOFF
HYPOTHESES={
'happy':'The customer feels happy and joyful in this message.',
'satisfied':'The customer expresses satisfaction with the product or service in this message.',
'neutral':'The customer communicates without expressing a positive or negative emotion in this message.',
'dissatisfied':'The customer expresses dissatisfaction with the product or service in this message.',
'angry':'The customer feels angry in this message.'}
WARNING='情绪是模型与原话词典特征形成的待核对候选，不确认消费者真实情绪或身份；相对分不是业务概率。未知不当中性，未自动回复或转人工。效果与性能优化留待后续独立项目。'
def encode(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def plan(source):
    out=[]
    for index,message in enumerate(source['messages']):
        if message['role']!='consumer':continue
        premise='\n'.join(('TARGET CUSTOMER' if i==index else 'CUSTOMER' if m['role']=='consumer' else m['role'].upper())+': '+m['text'] for i,m in enumerate(source['messages'][:index+1]))
        for label,hypothesis in HYPOTHESES.items():out.append(dict(message_id=message['id'],message_index=index,label=label,hypothesis=hypothesis,premise=premise))
    return out
