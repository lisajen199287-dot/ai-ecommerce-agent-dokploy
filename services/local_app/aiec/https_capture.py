"""Pinned HTTPS transport shared by Product pages and structured risk news."""
import http.client,ipaddress,socket,ssl,time
from urllib.parse import urlsplit
from .store import Failure,digest,now
def url_parts(url):
    try:
        if not isinstance(url, str):raise ValueError()
        p = urlsplit(url)
        if (not 1 <= len(url) <= 2000 or not url.isascii()
                or any(ord(c) < 33 or ord(c) == 127 for c in url) or '\\' in url
                or p.scheme != 'https' or not p.hostname or p.username is not None
                or p.password is not None or p.fragment):
            raise ValueError()
        p.port
        return p
    except (TypeError, ValueError):
        raise Failure(422, '商品链接需为无登录信息、无片段的完整HTTPS地址。') from None



def capture_https(url,check,configuration,*,media_type,method,label,maximum_bytes,alternate_media=()):
    p = url_parts(url);profile = configuration()
    fixture = profile is not None and url in profile['urls']
    if not fixture and p.port not in [None, 443]:
        raise Failure(403, '公开商品页面只允许HTTPS标准端口。', 'forbidden')
    connection = sock = None
    started = time.monotonic()

    def guard():
        check();configuration()
        if time.monotonic()-started > 15:
            raise Failure(504, label+'读取超过时限，未保存部分资料。', 'source_stale')

    try:
        guard()
        addresses = socket.getaddrinfo(p.hostname, p.port or 443, type=socket.SOCK_STREAM)
        if not addresses:
            raise OSError('No address')
        for _, _, _, _, address in addresses:
            ip = ipaddress.ip_address(address[0])
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if ip.is_multicast or not (ip.is_loopback if fixture else ip.is_global):
                raise Failure(403, label+'目标不是允许访问的公开地址。', 'forbidden')
        guard()
        family, kind, protocol, _, address = addresses[0]
        context = ssl.create_default_context(cadata=profile['ca_pem'] if fixture else None)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        sock = socket.socket(family, kind, protocol);sock.settimeout(5);sock.connect(address)
        # Connect to the checked numeric address once; TLS still authenticates the original hostname.
        sock = context.wrap_socket(sock, server_hostname=p.hostname)
        connection = http.client.HTTPSConnection(p.hostname, p.port or 443, context=context, timeout=5)
        connection.sock = sock
        guard()
        target = (p.path or '/') + ('?'+p.query if p.query else '')
        connection.request('GET', target, headers={'Accept':media_type, 'Accept-Encoding':'identity', 'User-Agent':'AIEC-local-product-capture/1'})
        response = connection.getresponse();guard()
        if response.status in [401, 403]:raise Failure(403, label+'拒绝读取；请使用允许保存的详情文本。', 'forbidden')
        if response.status == 429:raise Failure(429, label+'暂时限流，请稍后重新读取。', 'source_stale')
        if (response.status != 200 or response.headers.get_content_type() not in (media_type,*alternate_media)
                or response.headers.get_content_charset('utf-8').lower() not in ['utf-8', 'utf8']
                or response.headers.get('Content-Encoding', 'identity') != 'identity'):
            raise Failure(502, label+'状态、类型或编码不符；未跟随跳转或执行脚本。', 'source_stale')
        lengths = response.headers.get_all('Content-Length', [])
        declared = None
        if lengths:
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                raise Failure(502, label+'长度回执不明确，未保存资料。', 'source_stale')
            declared = int(lengths[0])
            if declared > maximum_bytes:raise Failure(413, label+'超过2MB，未截断保存。')
        chunks, size = [], 0
        while True:
            guard();chunk = response.read1(min(65536, maximum_bytes+1-size))
            if not chunk:break
            chunks.append(chunk);size += len(chunk)
            if size > maximum_bytes:raise Failure(413, label+'超过2MB，未截断保存。')
        raw = b''.join(chunks);guard()
        if declared is not None and declared != len(raw):
            raise Failure(502, label+'响应未完整读取，未保存截断资料。', 'source_stale')
        return dict(raw=raw, origin='fictional' if fixture else 'unverified_upload',
            receipt=dict(url=url, observed_at=now(), response_bytes=len(raw), response_sha256=digest(raw),
                status=200, content_type=response.headers.get_content_type(), tls_verified=True, peer_address=address[0],
                redirects_followed=0, scripts_executed=False, method=method))
    except Failure:
        raise
    except (OSError, ValueError, http.client.HTTPException):
        raise Failure(502, label+'连接、TLS或完整响应读取失败，旧商品与历史资料保留。', 'source_stale') from None
    finally:
        if connection:connection.close()
        elif sock:sock.close()
