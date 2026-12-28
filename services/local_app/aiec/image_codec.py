"""Bounded image decoding and independent output checks; no model imports."""
from dataclasses import dataclass
from io import BytesIO
import hashlib
import warnings
from PIL import Image, ImageOps, ImageChops

MAX_IMAGE_BYTES = 12_000_000
MAX_IMAGE_PIXELS = 24_000_000
MAX_OUTPUT_BYTES = 128_000_000
MEDIA = {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'WEBP': 'image/webp'}


class Rejected(ValueError):
    pass


@dataclass
class Decoded:
    image: Image.Image
    source_sha256: str
    media_type: str
    oriented: bool


def decode(data, *, maximum=MAX_IMAGE_BYTES):
    if not data or len(data) > maximum:
        raise Rejected('图片为空或超过本地字节上限。')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as source:
                fmt = source.format
                if fmt not in MEDIA or getattr(source, 'n_frames', 1) != 1:
                    raise Rejected('只支持单帧PNG、JPEG、WebP；扩展名不能代替真实格式。')
                if source.width * source.height > MAX_IMAGE_PIXELS or max(source.size) > 10000:
                    raise Rejected('图片最多2400万像素，任一边最多10000像素；没有缩小后偷偷处理。')
                source.verify()
            with Image.open(BytesIO(data)) as source:
                source.load()
                oriented = source.getexif().get(274, 1) != 1
                image = ImageOps.exif_transpose(source).convert('RGBA')
        if image.getchannel('A').getextrema()[1] == 0:
            raise Rejected('图片完全透明，没有可处理的可见前景。')
        return Decoded(image, hashlib.sha256(data).hexdigest(), MEDIA[fmt], oriented)
    except Rejected:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Rejected('图片内容无法完整解码，原文件没有转成其他格式蒙混接收。') from None


def png(image):
    stream = BytesIO()
    # A fresh pixel-only image prevents EXIF/GPS and source text from entering outputs.
    clean = Image.frombytes(image.mode, image.size, image.tobytes())
    clean.save(stream, format='PNG')
    return stream.getvalue()


def preview(image):
    small = image.copy()
    small.thumbnail((960, 960), Image.Resampling.LANCZOS)
    return png(small)


def inspect_output(source, content, mask):
    if len(content) > MAX_OUTPUT_BYTES or len(mask) > MAX_OUTPUT_BYTES:
        raise Rejected('模型输出超过本地128MB上限。')
    try:
        with Image.open(BytesIO(content)) as saved, Image.open(BytesIO(mask)) as alpha_file:
            if saved.format != 'PNG' or saved.mode != 'RGBA' or saved.size != source.image.size or saved.getexif() or saved.info or getattr(saved,'n_frames',1)!=1:
                raise Rejected('透明产物需要原向尺寸RGBA PNG且不含EXIF。')
            if alpha_file.format != 'PNG' or alpha_file.mode != 'L' or alpha_file.size != saved.size or alpha_file.info or getattr(alpha_file,'n_frames',1)!=1:
                raise Rejected('蒙版格式或尺寸与透明产物不符。')
            saved.load(); alpha_file.load()
            image, alpha = saved.copy(), saved.getchannel('A')
            if ImageChops.difference(alpha, alpha_file).getbbox():
                raise Rejected('透明产物与保存的实际蒙版不同。')
            if ImageChops.subtract(alpha, source.image.getchannel('A')).getextrema()[1]:
                raise Rejected('模型不能恢复来源中已透明的内容。')
            visible = alpha.point(lambda v: 255 if v else 0).convert('RGB')
            hidden = ImageChops.invert(visible)
            if ImageChops.multiply(image.convert('RGB'), hidden).getbbox():
                raise Rejected('完全透明像素仍含隐藏颜色。')
            if ImageChops.multiply(ImageChops.difference(image.convert('RGB'), source.image.convert('RGB')), visible).getbbox():
                raise Rejected('模型改变了可见来源像素的颜色。')
            hist = alpha.histogram(); total = alpha.width * alpha.height
            if not sum(hist[1:]):
                raise Rejected('本次模型没有保留可见前景，不能作为抠图成功发布。')
            return image, dict(alpha_min=alpha.getextrema()[0], alpha_max=alpha.getextrema()[1],
                transparent_fraction=hist[0] / total, partial_fraction=sum(hist[1:255]) / total,
                foreground_fraction_at_128=sum(hist[128:]) / total)
    except Rejected:
        raise
    except (OSError, ValueError, SyntaxError):
        raise Rejected('模型产物无法独立解码核对。') from None
