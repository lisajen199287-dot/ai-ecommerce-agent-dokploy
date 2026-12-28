"""Literal source-bound context observations; no intent or ownership inference."""
import re
from .store import Failure

METHOD='source-quoted-context-v1'
REFERENCE=re.compile(r'(?<![A-Za-z0-9_])(?:ORDER|ORD|SKU)[-_][A-Za-z0-9][A-Za-z0-9_-]{0,63}(?![A-Za-z0-9_-])')


def observe(messages):
    entities=[];topic=None
    for message in messages:
        if message['visibility']!='public':continue
        text=message['text']
        for match in REFERENCE.finditer(text):
            value=match.group();entities.append(dict(type='product_reference' if value.startswith('SKU') else 'order_reference',
                value=value,message_id=message['id'],start=match.start(),end=match.end(),offset_unit='unicode_codepoint',
                sender=message['sender'],meaning='literal_mention_only',ownership='unverified'))
            if len(entities)>2000:raise Failure(413,'完整上下文的文字引用观察超过2000条；未发布截断结果。')
        if message['sender']=='consumer' and text.strip():
            topic=dict(value=text[:160],message_id=message['id'],start=0,end=min(160,len(text)),
                method='quoted_latest_public_consumer_excerpt',semantic_topic='unverified')
    variants={kind:{v['value'] for v in entities if v['type']==kind} for kind in ['product_reference','order_reference']}
    for entity in entities:entity['ambiguous_reference']=len(variants[entity['type']])>1
    return dict(method=METHOD,entities=entities,topic=topic,reference_resolution='unverified',
        explanation='只保留原话引用，不判断订单归属、消费者身份或代词指代；意图与通用实体模型另行核验。')


def verify(messages,observations):
    if observations.get('method')!=METHOD or observations.get('reference_resolution')!='unverified':
        raise Failure(502,'上下文观察方法或指代核验状态不同；未发布。','internal_error')
    people={m['id']:m for m in messages};actual=[]
    variants={'product_reference':set(),'order_reference':set()}
    for message in messages:
        if message['visibility']=='public':
            for match in REFERENCE.finditer(message['text']):variants['product_reference' if match.group().startswith('SKU') else 'order_reference'].add(match.group())
    for entity in observations['entities']:
        message=people.get(entity['message_id']);start,end=entity['start'],entity['end']
        if (message is None or message['visibility']!='public' or type(start)is not int or type(end)is not int
                or not 0<=start<end<=len(message['text']) or message['text'][start:end]!=entity['value']
                or not REFERENCE.fullmatch(entity['value']) or entity['offset_unit']!='unicode_codepoint'):
            raise Failure(502,'上下文引用与原话位置不同；未发布。','internal_error')
        actual.append((entity['message_id'],start,end,entity['value']))
        kind='product_reference' if entity['value'].startswith('SKU') else 'order_reference'
        if (entity.get('type')!=kind or entity.get('sender')!=message['sender']
                or entity.get('meaning')!='literal_mention_only' or entity.get('ownership')!='unverified'
                or entity.get('ambiguous_reference') is not (len(variants[kind])>1)):
            raise Failure(502,'原话引用被赋予未核验的身份、归属或含义；未发布。','internal_error')
    expected=[(m['id'],v.start(),v.end(),v.group()) for m in messages if m['visibility']=='public' for v in REFERENCE.finditer(m['text'])]
    if actual!=expected:raise Failure(502,'上下文引用不完整或不属于原话；未发布。','internal_error')
    latest=next((m for m in reversed(messages) if m['visibility']=='public' and m['sender']=='consumer' and m['text'].strip()),None)
    topic=observations['topic']
    if (latest is None)!=(topic is None) or latest and (topic['message_id']!=latest['id'] or topic['start']!=0 or topic['end']!=min(160,len(latest['text'])) or topic['value']!=latest['text'][:160]):
        raise Failure(502,'主题节选与最近顾客原话不同；未发布。','internal_error')
    if topic and (topic.get('method')!='quoted_latest_public_consumer_excerpt' or topic.get('semantic_topic')!='unverified'):
        raise Failure(502,'原话节选不能标为已核验的语义主题；未发布。','internal_error')
