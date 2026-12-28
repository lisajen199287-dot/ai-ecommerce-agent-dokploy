"""Explicit format selection; unknown preference is never inferred from a request."""
from .store import Failure

FORMATS=['text','image','voice']
IMAGE_NOTICE='Reference image only. The requested colour, variant and availability are not verified.'
WARNING='自有本机测试回复；签名收件不证明Zendesk能力、真实接收人身份或消费者送达。'


def formats(requested,capability,preference,image_type,voice_available,allow_fallback):
    if not isinstance(requested,list) or not 1<=len(requested)<=3 or any(v not in FORMATS for v in requested) or len(set(requested))!=len(requested):raise Failure(422,'明确选择不重复的文字、图片或语音形式。')
    reasons=[];candidates=list(requested)
    if preference:
        preferred=next((v for v in preference if v in requested),None)
        if preferred:candidates=[preferred];reasons.append('使用已明确记录的形式偏好；未把其他请求视为同等偏好。')
        else:reasons.append('已记录偏好与本次明确请求不重合；保留本次请求，不推断新偏好。')
    else:reasons.append('消费者形式偏好未知；仅组合本次明确请求，不声称符合真实偏好。')
    selected=[];unavailable=[]
    for value in candidates:
        if value not in capability['formats']:unavailable.append(value+'：当前签名测试渠道不支持。')
        elif value=='image' and (image_type is None or image_type not in capability['image_types']):unavailable.append('image：缺少明确同商品参考图片或渠道不支持原图片类型。')
        elif value=='voice' and (not voice_available or 'audio/wav' not in capability['voice_types']):unavailable.append('voice：固定语音渲染未配置、版本未明确或渠道不支持WAV。')
        else:selected.append(value)
    if unavailable and not allow_fallback:raise Failure(503,'请求形式不可用且未批准文字回退；未静默删去形式。','capability_unverified')
    if unavailable and allow_fallback and 'text' in capability['formats'] and 'text' not in selected:selected.append('text')
    if not selected:raise Failure(503,'没有可核验的回复形式；未把未知渠道默认为可发文字。','capability_unverified')
    return selected,reasons+unavailable


def text_for(reply,selected):return reply+('\n\n'+IMAGE_NOTICE if 'image' in selected else '')
