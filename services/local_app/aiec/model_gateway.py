"""Server-only CII text and Seedream clients. No caller-chosen URLs or automatic retries."""
import base64
import json
import math
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from PIL import Image

from .image_codec import decode, png
from .store import Failure

TEXT_URL = 'https://token.cii-group.com/v1/chat/completions'
IMAGE_URL = 'https://token.cii-group.com/api/v3/images/generations'
TEXT_MODEL = 'deepseek-v4-1-flash-261017'
IMAGE_MODEL = os.getenv('AIEC_SEEDREAM_MODEL') or 'doubao-seedream-5-0-pro-260628'
MAX_IMAGE = 18_000_000
AD = """你是中文电商海报编辑。用户给出的是创意提示词，可能只有主题、用途或情绪。
直接创作一张广告图的中文短文案。不要提问、分析或要求补充卖点。将“卖点图、海报、主图”等视为用途。
title 是 3 至 10 个字的海报标题，text 是 1 至 2 句共 12 至 32 个字的正文。
场景类提示词可以只写日常情境。商品不明时不猜测品类。禁止杜撰材质、参数、功效、价格、优惠或背书。
只输出 JSON 对象，两个字段均为字符串。"""
TONES = {'square':'柔和的暖米色晨光，浅色背景', 'portrait':'深墨绿色调，低调柔光，深色背景',
         'landscape':'通透明亮的晴空蓝与白色，自然光', 'custom':'自然光，简洁背景'}
PRESETS = {
    'square':(1080,1080,'方形海报，上方约三分之一排版标题、正文，商品置于下方中央。'),
    'portrait':(1080,1350,'竖版海报，标题与正文在上方，商品在中下方，浅色字。'),
    'landscape':(1200,628,'横版广告，左侧四成排版标题、正文，右侧为商品和场景。'),
}


def configured():
    return bool(os.environ.get('AIEC_GATEWAY_API_KEY') or os.environ.get('AIEC_GATEWAY_KEY_FILE'))


def credential():
    value = os.environ.get('AIEC_GATEWAY_API_KEY', '').strip()
    filename = os.environ.get('AIEC_GATEWAY_KEY_FILE')
    if not value and filename:
        try:
            value = Path(filename).read_text(encoding='utf-8').strip()
        except (OSError, ValueError):
            pass
    if not value or not value.isascii() or not value.isprintable() or ' ' in value:
        raise Failure(503, '模型网关尚未配置，请检查后端密钥。')
    return value


def error_category(response):
    # Keep credentials, signed URLs, upstream text and user inputs out of application logs.
    chunk = next(response.iter_bytes(chunk_size=8192), b'').decode('utf-8','ignore').lower()
    for category, terms in (
        ('model', ('modelnotopen','modelnotfound','model_not_found','deploymentnotfound','model does not exist','模型不存在','未开通')),
        ('channel', ('no available channel','no channel','无可用渠道','无可用通道')),
        ('route', ('invalid url','unsupported path','no route','404 page not found','404 not found','路由不存在')),
        ('image', ('image url','reference image','invalidimage','image_url','invalid image','base64','参考图')),
        ('size', ('resolution','aspect ratio','size','pixel','尺寸')),
        ('content', ('sensitive','moderation','safety','违规')),
        ('quota', ('quota','balance','余额','额度')),
        ('format', ('output_format','response_format','b64_json')),
    ):
        if any(term in chunk for term in terms):
            return category
    return 'other'


def read_response(response, limit):
    if response.status_code in (401, 403):
        raise Failure(502, '模型网关拒绝访问，请检查密钥和模型权限。')
    if response.status_code == 404:
        raise Failure(502, '模型接口未找到（404），请检查网关的模型和渠道配置。')
    if response.status_code == 429:
        raise Failure(429, '模型网关请求过多或额度不足，请稍后重试。')
    if response.status_code == 402:
        raise Failure(502, '模型网关额度不足，请检查可用额度。')
    if not response.is_success:
        raise Failure(502, '模型请求未完成，请在网关查看本次用量和错误记录。')
    content = bytearray()
    for part in response.iter_bytes(chunk_size=65536):
        if len(content) + len(part) > limit:
            raise Failure(502, '模型返回的数据过大，请更换模板或缩小尺寸。')
        content.extend(part)
    return bytes(content)


def request_model(endpoint, payload):
    image = endpoint == 'images/generations'
    headers = {'Authorization':'Bearer ' + credential(), 'Accept':'application/json'}
    try:
        with httpx.stream('POST', IMAGE_URL if image else TEXT_URL, headers=headers, json=payload, trust_env=False,
                          timeout=httpx.Timeout(88 if image else 55, connect=8), follow_redirects=False) as r:
            category = 'ok' if r.is_success else error_category(r)
            logging.getLogger('uvicorn.error').info('AI gateway %s model=%s status=%d category=%s',
                                                    endpoint,payload['model'],r.status_code,category)
            if category=='model':
                raise Failure(502,'网关未开通当前模型，请检查模型名称与权限。')
            if category=='channel':
                raise Failure(502,'模型网关暂时没有可用渠道，请检查网关配置。')
            if category=='content':
                raise Failure(422,'模型未接受这次创意内容，请调整提示词或参考图。')
            body = read_response(r, 25_000_000 if image else 512_000)
        return json.loads(body)
    except httpx.TimeoutException:
        raise Failure(504, '等待模型超时，请先核对网关用量再重试。') from None
    except (httpx.HTTPError, ValueError, RecursionError):
        raise Failure(502, '模型网关响应异常，请先核对网关用量再重试。') from None


def text_fields(instruction, data, keys, temperature=0.45):
    messages = [{'role':'system','content':instruction + '\n只返回这些字段：' + '、'.join(keys) + '。'},
                {'role':'user','content':json.dumps(data, ensure_ascii=False)}]
    reply = request_model('chat/completions', dict(model=TEXT_MODEL, messages=messages,
                                                   stream=False, temperature=temperature))
    try:
        text = reply['choices'][0]['message']['content'].strip()
        # Some channels add a Markdown fence around an otherwise valid object.
        fields = json.loads(text[text.index('{'):text.rindex('}')+1])
        if not isinstance(fields, dict) or any(not isinstance(fields.get(k), str) or len(fields[k]) > 2000
                                               or '\0' in fields[k] for k in keys):
            raise ValueError()
        return {k:fields[k].strip() for k in keys}
    except (KeyError, IndexError, AttributeError, TypeError, ValueError, RecursionError):
        raise Failure(502, '文本模型没有返回可用文案，请重试。') from None


def image_size(width, height):
    # Seedream 5 Pro/Flash support the standard poster sizes and at least 921,600 pixels.
    if 921600 <= width*height <= 4624220 and 1/16 <= width/height <= 16:
        return f'{width}x{height}'
    ratio = min(16, max(1/16, width/height))
    w = math.ceil(math.sqrt(1_048_576 * ratio) / 16) * 16
    h = math.ceil(math.sqrt(1_048_576 / ratio) / 16) * 16
    return f'{w}x{h}'


def image_bytes(item):
    if item.get('b64_json'):
        return base64.b64decode(item['b64_json'],validate=True)
    # The gateway can return a signed provider URL even for a base64 request.
    url = item['url']
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.port not in (None,443) or parts.username is not None
            or not parts.hostname or not (parts.hostname == 'token.cii-group.com'
              or parts.hostname.endswith(('.volces.com','.byteimg.com','.volccdn.com')))):
        raise ValueError()
    with httpx.stream('GET', url, timeout=14, trust_env=False, follow_redirects=False) as r:
        return read_response(r, MAX_IMAGE)


def reference_url(raw, *, product=False):
    """Re-encode pixels only. Never forward an original upload, its metadata or a local path."""
    try:
        image = decode(raw, maximum=128_000_000).image
    except ValueError:
        raise Failure(422, '参考图无法读取，请更换商品图或模板。') from None
    if product:
        bounds = image.getchannel('A').point(lambda v: 255 if v > 18 else 0).getbbox()
        if not bounds:
            raise Failure(422, '抠图未识别到商品，请更换商品图。')
        image = image.crop(bounds)
    image.thumbnail((1536,1536), Image.Resampling.LANCZOS)
    # Give very small or narrow products a neutral transparent margin.
    w, h = image.size
    if product or min(w,h) <= 14:
        pad = max(12, round(max(w,h)*0.055))
        padded = Image.new('RGBA',(w+2*pad,h+2*pad))
        padded.paste(image,(pad,pad))
        image = padded
    return 'data:image/png;base64,' + base64.b64encode(png(image)).decode('ascii')


def visual(prompt, title, text, direction, width, height, product=None, template=None):
    refs = []
    instructions = []
    if product:
        refs.append(reference_url(product,product=True))
        instructions.append('参考图一是唯一商品。精确保留主体轮廓、材质、颜色、细节、标志和数量。'
                            '结合主题设计真实场景，重新匹配光线、透视、环境反射和自然接触阴影，商品清晰醒目，'
                            '置于有承托的场景中，禁止贴纸、悬浮抠图、白边或圆形色块托底。')
    else:
        instructions.append('从创意主题中提炼主视觉，创作具象的商品广告摄影场景。')
    if template:
        refs.append(reference_url(template))
        instructions.append(('参考图二' if product else '参考图一')+'是设计底图，只参考其风格、配色与构图。')
    description = '\n'.join([
        '创作一张可以直接使用的中文电商广告成品海报，全幅实景商业摄影，具有明确焦点和空间纵深。',
        '创意主题（不要直接印刷）：'+prompt,
        *instructions, direction,
        '图文统一设计。在留白区使用清晰的中文字体，主标题醒目，正文自然分行，周围留出安全边距，'
        '不要遮挡主体。只逐字排入下方标题与正文，不要添加其他标语、说明、价格、按钮、边框或虚构卖点。',
        '主标题：'+title, '正文：'+text,
    ])
    payload = dict(model=IMAGE_MODEL, prompt=description, size=image_size(width,height),
                   response_format='b64_json',output_format='png')
    if refs:
        payload['image'] = refs[0] if len(refs)==1 else refs
    reply = request_model('images/generations', payload)
    try:
        if reply.get('error') or reply['data'][0].get('error'):
            raise Failure(502,'图片生成失败，请检查本次请求的记录。')
        raw = image_bytes(reply['data'][0])
        artwork = decode(raw, maximum=MAX_IMAGE).image
        if max(artwork.size)<256:
            raise ValueError()
        # The image model supplies the entire poster. Only normalize its export dimensions.
        if artwork.size != (width,height):
            artwork = artwork.resize((width,height), Image.Resampling.LANCZOS)
        return png(artwork)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, httpx.HTTPError):
        raise Failure(502, '未收到有效图片，请在网关核对结果与用量。') from None
