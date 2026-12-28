"""Fixed A4/300dpi pages using pinned CJK/emoji glyphs, without font substitution."""
from io import BytesIO
import math
import regex
import xml.etree.ElementTree as ET
from PIL import Image,ImageDraw
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.lib.utils import ImageReader
from reportlab.lib.pagesizes import A4
from .font_resources import FontSet
from .creative_render import TextLayout
from .store import Failure,digest

W,H=2480,3508
LEFT,RIGHT,TOP,BOTTOM=180,2300,230,3240
INK='#183a3f';BODY='#202b30';MUTED='#4d6267'

def svg_image(content,width,check):
    if len(content)>2*1024*1024 or b'<!' in content:raise Failure(422,'报告SVG结构或长度不受支持，未调用外部解析器。')
    try:root=ET.fromstring(content);view=[float(v) for v in root.attrib['viewBox'].split()]
    except (ET.ParseError,ValueError,KeyError):raise Failure(422,'固定图表SVG无法解析。') from None
    if len(view)!=4 or view[:2]!=[0,0] or view[2]!=1000 or view[3]!=300:raise Failure(422,'折线/柱状图需为明确固定视窗。')
    allowed={'svg','title','line','circle','rect','text','tspan'}
    if any(e.tag.split('}')[-1] not in allowed or any('href' in k.lower() or k.lower().startswith('on') for k in e.attrib) for e in root.iter()):raise Failure(422,'SVG含不允许的元素/外部资源，未执行。')
    scale=width/1000;image=Image.new('RGBA',(width,round(300*scale)),'white');draw=ImageDraw.Draw(image)
    def n(e,k,default=None):
        try:v=float(e.attrib[k]) if k in e.attrib else default
        except ValueError:raise Failure(422,'SVG图形坐标无效。') from None
        if v is None or not math.isfinite(v) or abs(v)>10000:raise Failure(422,'SVG坐标超出有界图形区域。')
        return v*scale
    for e in root.iter():
        check();tag=e.tag.split('}')[-1]
        if tag=='line':draw.line((n(e,'x1'),n(e,'y1'),n(e,'x2'),n(e,'y2')),fill=INK,width=max(1,round(n(e,'stroke-width',1))))
        if tag=='circle':
            x,y,r=n(e,'cx'),n(e,'cy'),n(e,'r');draw.ellipse((x-r,y-r,x+r,y+r),fill=INK)
        if tag=='rect':
            x,y=n(e,'x',0),n(e,'y',0);width_,height=n(e,'width'),n(e,'height')
            if width_<0 or height<0:raise Failure(422,'SVG矩形尺寸无效。')
            draw.rectangle((x,y,x+width_,y+height),fill='white' if e.attrib.get('fill')=='white' else INK)
    # Exact title/unit/caption text is laid out outside the plot at readable size.
    return image

class Pages:
    def __init__(self,font_data,check):
        self.layout=TextLayout(FontSet(font_data,'zh'));self.check=check;self.pages=[[]];self.y=TOP;self.characters=0
    def ensure(self,height):
        if height>BOTTOM-TOP:raise Failure(413,'单个报告元素超过一页容量，未截断。')
        if self.y+height>BOTTOM:
            if len(self.pages)>=200:raise Failure(413,'固定PDF超过200页，未截断或发布部分导出。')
            self.pages.append([]);self.y=TOP
    def paragraph(self,value,size=42,color=BODY,indent=0,gap=20):
        self.check();value=str(value);self.characters+=len(value)
        if self.characters>250000:raise Failure(413,'PDF文字超过250000字符，未截断。')
        width=RIGHT-LEFT-indent;lines=[];line=''
        # Keep bounded ASCII words/UUIDs/absolute timestamps intact when they fit.
        # Longer tokens still wrap at grapheme boundaries without dropping text.
        for token_index,token in enumerate(regex.findall(r'[\x21-\x7e]+|\X',value,timeout=.1)):
            if token_index%64==0:self.check()
            if token in ['\n','\r','\r\n']:lines.append(line);line='';continue
            if self.layout.metrics(line+token,size)['width']<=width:line+=token;continue
            if line:lines.append(line);line=''
            split=self.layout.lines(token,size,width,self.check);lines.extend(split[:-1]);line=split[-1]
        lines.append(line)
        for line in lines:
            metrics=self.layout.metrics(line,size);height=max(round(size*1.5),metrics['height']);self.ensure(height)
            self.pages[-1].append(dict(kind='text',text=line,x=LEFT+indent,y=self.y,width=width,height=height,size=size,color=color));self.y+=height
        self.y+=gap
    def chart(self,artifact,title):
        if artifact['kind'] not in ['line','bar']:return
        heading=title+' / 图表';lines=self.layout.lines(heading,46,RIGHT-LEFT,self.check);heading_height=sum(max(69,self.layout.metrics(line,46)['height']) for line in lines)+12
        self.ensure(745+heading_height);self.paragraph(heading,46,INK,gap=12);self.pages[-1].append(dict(kind='chart',content=artifact['content'],x=LEFT,y=self.y,width=RIGHT-LEFT,height=636));self.y+=660
    def table(self,series):
        self.paragraph('逐条数值 / 单位 '+series['definition']['unit'],48,INK)
        self.paragraph('口径 '+series['definition']['basis'],36,MUTED)
        widths=[900,740,480]
        def row(values,header=False):
            cells=[self.layout.lines(str(v),36,width-30,self.check) for v,width in zip(values,widths)]
            height=max(len(c) for c in cells)*55+22;before=len(self.pages);self.ensure(height)
            if len(self.pages)!=before and not header:row(['标签或绝对时刻','精确数值','来源记录'],True);self.ensure(height)
            self.pages[-1].append(dict(kind='row',cells=cells,x=LEFT,y=self.y,widths=widths,height=height,header=header));self.y+=height
        row(['标签或绝对时刻','精确数值','来源记录'],True)
        for point in series['points']:
            self.check();values=[point['label'],point['value'] if point['value'] is not None else '未知',point['record_id']];self.characters+=sum(len(str(v)) for v in values)
            if self.characters>250000:raise Failure(413,'PDF文字超过250000字符，未截断。')
            row(values)
        if not series['points']:self.paragraph('此窗口无可用观测记录，未显示为0。',36)
        self.y+=26
    def draw_text(self,page,value,x,y,width,height,size,color):
        self.layout.draw(page,dict(id='report-text',font_size=size,width=width,height=height,x=x,y=y,align='left',color=color),value,self.check)

def pdf(report,provenance,entries,font_data,check):
    flow=Pages(font_data,check)
    flow.paragraph('AI 电商智能体 · 市场报告',76,INK,gap=28)
    flow.paragraph(report['window']['market']+' / '+report['window']['time_zone'],44,INK)
    flow.paragraph('窗口 '+report['window']['start']+' 至 '+report['window']['end'],34,MUTED)
    flow.paragraph('报告版本 '+report['version']['id'],30,MUTED)
    flow.paragraph('SHA256 '+report['version']['sha256'],28,MUTED,gap=38)
    for i,section in enumerate(report['sections']):
        flow.ensure(180);flow.paragraph(section['title'],58,INK);flow.paragraph(section['text'])
        if section['gaps']:
            flow.paragraph('数据缺口',42,INK)
            for gap in section['gaps']:flow.paragraph('- '+gap,38,MUTED,indent=20)
        for artifact in entries[i]['charts']:
            flow.paragraph('固定附件 '+artifact['version']['id'],28,MUTED)
            flow.paragraph('SHA256 '+artifact['version']['sha256'],26,MUTED)
            if artifact['kind'] in ['line','bar']:
                flow.chart(artifact,section['title']);flow.paragraph('缺失未补零；精确数值、单位和原始记录见下表。',30,MUTED)
        if entries[i].get('series'):flow.table(entries[i]['series'])
        flow.paragraph('固定引用',42,INK)
        for source in section['evidence']:
            flow.paragraph(source['version']['id']+' / v'+str(source['version']['revision'])+' / '+source['origin']+' / '+source['evidence_type'],28,MUTED)
            flow.paragraph('SHA256 '+source['version']['sha256'],26,MUTED)
    flow.paragraph('生成依据',50,INK);flow.paragraph('报告时点 '+provenance['as_of'],34,MUTED)
    for gap in provenance['gaps']:flow.paragraph('- '+gap,34,MUTED)
    out=BytesIO();pdf=pdf_canvas.Canvas(out,pagesize=A4,pageCompression=1,invariant=1)
    pdf.setTitle('AI 电商智能体 · 市场报告');pdf.setSubject('report-sha256:'+report['version']['sha256']);pdf.setAuthor('AI 电商智能体')
    total_png=0
    for index,commands in enumerate(flow.pages):
        check();page=Image.new('RGBA',(W,H),'white')
        flow.draw_text(page,'AI 电商智能体 / 市场洞察',LEFT,80,RIGHT-LEFT,80,30,INK)
        for item in commands:
            check();kind=item['kind']
            if kind=='text':flow.draw_text(page,item['text'],item['x'],item['y'],item['width'],item['height'],item['size'],item['color'])
            if kind=='chart':page.alpha_composite(svg_image(item['content'],item['width'],check),(item['x'],round(item['y'])))
            if kind=='row':
                draw=ImageDraw.Draw(page);x=item['x']
                if item['header']:draw.rectangle((x,item['y'],RIGHT,item['y']+item['height']),fill='#e6eeed')
                for lines,width in zip(item['cells'],item['widths']):
                    for n,line in enumerate(lines):flow.draw_text(page,line,x+10,item['y']+10+n*55,width-30,55,36,INK if item['header'] else BODY)
                    x+=width
                draw.line((LEFT,item['y']+item['height'],RIGHT,item['y']+item['height']),fill='#bbc9c6',width=2)
        footer=report['version']['id']+' / '+str(index+1)+' / '+str(len(flow.pages))
        flow.draw_text(page,footer,LEFT,3370,RIGHT-LEFT,70,28,MUTED)
        image=BytesIO();page.convert('RGB').save(image,format='PNG',compress_level=6);total_png+=image.tell()
        if total_png>64*1024*1024:raise Failure(413,'PDF页面图片超过64MiB，未发布部分导出。')
        image.seek(0);pdf.drawImage(ImageReader(image),0,0,width=A4[0],height=A4[1]);pdf.showPage();check()
    pdf.save();content=out.getvalue()
    if len(content)>64*1024*1024:raise Failure(413,'PDF超过64MiB，未发布部分导出。')
    return dict(content=content,pages=len(flow.pages),layout_sha256=digest([[{k:v for k,v in item.items() if k!='content'} for item in page] for page in flow.pages]),page_size_px=[W,H],dpi=300)
