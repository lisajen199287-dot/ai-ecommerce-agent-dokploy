"""Versioned layout rendering: preserve all text, reject overflow and missing glyphs."""
from io import BytesIO
import math
import regex
from PIL import Image,ImageDraw
from .font_resources import FontSet
from .image_codec import decode,png,Rejected,MAX_OUTPUT_BYTES
from .templates import validate_layout
from .store import Failure


class TextLayout:
    def __init__(self,fonts):self.fonts=fonts;self.glyphs={}

    def runs(self,text):
        result=[]
        for cluster in regex.findall(r'\X',text,timeout=.1):
            kind=self.fonts.kind(cluster)
            if kind=='newline':raise Failure(422,'排版行仍包含未分行的换行符。')
            if kind=='cjk' and result and result[-1][0]==kind:result[-1]=(kind,result[-1][1]+cluster)
            else:result.append((kind,cluster))
        return result

    def glyph(self,text,size):
        key=(text,size)
        if key not in self.glyphs:
            font=self.fonts.font(109,True);box=font.getbbox(text,anchor='lt');w,h=box[2]-box[0],box[3]-box[1]
            if w<=0 or h<=0:raise Failure(422,'表情字形为空，没有静默省略。')
            image=Image.new('RGBA',(w,h));ImageDraw.Draw(image).text((-box[0],-box[1]),text,font=font,anchor='lt',embedded_color=True)
            image=image.resize((max(1,round(w*size/h)),size),Image.Resampling.LANCZOS)
            self.glyphs[key]=(image,font.getlength(text)*size/h)
        return self.glyphs[key]

    def metrics(self,text,size):
        runs=self.runs(text);font=self.fonts.font(size);x=0.;left=right=top=bottom=0.
        for kind,value in runs:
            if kind=='cjk':box=font.getbbox(value,anchor='ls');advance=font.getlength(value)
            else:
                image,advance=self.glyph(value,size);box=(0,-size,image.width,0)
            left=min(left,x+box[0]);right=max(right,x+box[2]);top=min(top,box[1]);bottom=max(bottom,box[3]);x+=advance
        ascent=max(size,-top);descent=max(math.ceil(size*.25),bottom)
        return dict(runs=runs,width=math.ceil(max(x,right)-left),left=left,ascent=math.ceil(ascent),height=math.ceil(ascent+descent))

    def lines(self,text,size,width,check):
        result=[];count=0
        for paragraph in regex.split(r'\r\n|\r|\n',text,timeout=.1):
            line=''
            for cluster in regex.findall(r'\X',paragraph,timeout=.1):
                count+=1
                if count%64==0:check()
                candidate=line+cluster
                if self.metrics(candidate,size)['width']<=width:line=candidate;continue
                if not line:raise Failure(422,'单个字形宽于模板文字区域，请修改模板字号或宽度。')
                # Prefer the last whitespace boundary, keeping every original character.
                boundaries=[m.end() for m in regex.finditer(r'\s+',line,timeout=.1) if m.end()<len(line)]
                if boundaries:
                    split=boundaries[-1];result.append(line[:split]);line=line[split:]+cluster
                    if self.metrics(line,size)['width']<=width:continue
                    cluster=line;line=''
                    for char in regex.findall(r'\X',cluster,timeout=.1):
                        if line and self.metrics(line+char,size)['width']>width:result.append(line);line=''
                        if self.metrics(char,size)['width']>width:raise Failure(422,'单个字形宽于模板文字区域，请修改模板。')
                        line+=char
                else:result.append(line);line=cluster
                if self.metrics(line,size)['width']>width:raise Failure(422,'单个字形宽于模板文字区域，请修改模板。')
            result.append(line)
        return result

    def draw(self,canvas,layer,text,check):
        if not text:return []
        size=layer['font_size'];lines=self.lines(text,size,layer['width'],check);metrics=[self.metrics(line,size) for line in lines]
        if sum(m['height'] for m in metrics)>layer['height']:raise Failure(422,f"模板{layer['id']}文字超出高度，请修改文案或模板；没有缩小字号、删字或导出截断图片。")
        y=layer['y'];positions=[];draw=ImageDraw.Draw(canvas)
        for value,m in zip(lines,metrics):
            check();extra=layer['width']-m['width'];offset=0 if layer['align']=='left' else extra/2 if layer['align']=='center' else extra;x=layer['x']+offset-m['left'];baseline=y+m['ascent'];start=x
            for kind,run in m['runs']:
                if kind=='cjk':
                    font=self.fonts.font(size);draw.text((x,baseline),run,font=font,fill=layer['color'],anchor='ls');x+=font.getlength(run)
                else:
                    glyph,advance=self.glyph(run,size);canvas.alpha_composite(glyph,(round(x),round(baseline-size)));x+=advance
            positions.append(dict(text=value,x=round(start,4),y=y,width=m['width'],height=m['height']));y+=m['height']
        return positions


def render(layout,copy,subject_content,font_data,check=lambda:None):
    validate_layout(layout);check()
    try:subject=decode(subject_content,maximum=MAX_OUTPUT_BYTES).image
    except Rejected as error:raise Failure(422,str(error)) from None
    if subject.getchannel('A').getextrema()[0]==255:raise Failure(422,'合成需要有透明像素的商品图，请先处理背景或上传透明PNG。')
    fonts=FontSet(font_data,copy['language']);text=TextLayout(fonts);size=layout['canvas'];canvas=Image.new('RGBA',(size['width'],size['height']),size['background']);placements=[]
    for layer in layout['layers']:
        check()
        if layer['kind']=='subject':
            ratio=min(layer['width']/subject.width,layer['height']/subject.height);w=max(1,min(layer['width'],round(subject.width*ratio)));h=max(1,min(layer['height'],round(subject.height*ratio)));x=layer['x']+(layer['width']-w)//2;y=layer['y']+(layer['height']-h)//2
            canvas.alpha_composite(subject.resize((w,h),Image.Resampling.LANCZOS),(x,y));placements.append(dict(layer_id=layer['id'],kind='subject',x=x,y=y,width=w,height=h))
        else:
            role=layer['role']
            if role not in copy and role!='cta':raise Failure(422,'模板文字字段与固定文案不同，请核对输入。')
            placements.append(dict(layer_id=layer['id'],kind='text',field=role,binding_state='provided' if role in copy else 'optional_empty',lines=text.draw(canvas,layer,copy.get(role,''),check)))
    check();content=png(canvas)
    if len(content)>128_000_000:raise Failure(413,'合成图片超过128MB，未发布部分产物。')
    with Image.open(BytesIO(content)) as saved:
        if saved.size!=(size['width'],size['height']) or saved.format!='PNG' or saved.getexif() or saved.info:raise Failure(500,'合成产物独立核对失败，未发布。','internal_error')
        saved.load()
    return dict(content=content,placements=placements,dimensions=dict(width=size['width'],height=size['height']),font_face_index=fonts.index)
