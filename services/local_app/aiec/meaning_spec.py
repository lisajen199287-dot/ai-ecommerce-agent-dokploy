"""Fixed semantic relation plan; mentions are candidates, never business facts."""
import json,re
try:from .intent_spec import VERSIONS,CUTOFF
except ImportError:from intent_spec import VERSIONS,CUTOFF
WARNING='语义条件与指代均为固定模型候选，需人工核对；未知信息不补造，不确认商品事实、价格、身份、购买或发送权限。模型效果与性能优化留待后续独立项目。'
FRAMES={
'question':'The last customer message asks a question that needs an answer.',
'ellipsis':'The last customer message leaves out details and depends on earlier conversation.',
'changed_constraint':'The last customer message changes or withdraws a previously stated preference.',
'missing_information':'The conversation leaves necessary product or order information unknown.'}
# This list only locates literal referring spans; the NLI model scores each possible antecedent.
REFERENCES=re.compile(r'\b(?:it|its|them|they|that|those|this|these)\b|这个|那个|这些|那些|它们|它|上述|前者|后者',re.I)
def encode(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def premise(s):return '\n'.join(('LATEST CUSTOMER' if m['id']==s['latest_message_id'] else m['role'].upper())+': '+m['text'] for m in s['messages'])
def plan(s):
    out=[dict(label=k,kind='frame',hypothesis=h) for k,h in FRAMES.items()]
    latest=next(m for m in s['messages'] if m['id']==s['latest_message_id'])
    for i,e in enumerate(s['entities']):
        if e['message_id']==s['latest_message_id']:
            out.append(dict(label='condition:'+str(i),kind='condition',entity_index=i,hypothesis='In the last customer message, '+encode(e['text'])+' is a requested '+e['kind']+' condition, rather than a rejected or withdrawn condition.'))
    for i,ref in enumerate(s['references']):
        for j,e in enumerate(s['antecedents']):
            out.append(dict(label='reference:'+str(i)+':'+str(j),kind='reference',reference_index=i,antecedent_index=j,hypothesis='In the last customer message, the expression '+encode(ref['text'])+' refers to '+encode(e['text'])+' mentioned earlier in the conversation.'))
    return out
