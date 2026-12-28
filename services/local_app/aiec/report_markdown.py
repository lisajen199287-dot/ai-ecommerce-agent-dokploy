"""Editable report text with fixed SVG and plain numerical table fallback."""
import html
from .store import Failure

SPECIAL='\\'+chr(96)+'*_{}[]()#+.!|>-'
def text(value):
    value=html.escape(str(value),quote=False)
    return ''.join('\\'+c if c in SPECIAL else c for c in value)

def markdown(report,provenance,entries):
    lines=['# AI 电商智能体 · 市场报告','',text('报告版本 '+report['version']['id']+' / SHA256 '+report['version']['sha256']),'',
        text('窗口 '+report['window']['start']+' 至 '+report['window']['end']+' / '+report['window']['time_zone']+' / '+report['window']['market']),'',
        '图表SVG原文已内嵌；不支持内嵌SVG的查看器可用下方同源数值表核对。','']
    for i,section in enumerate(report['sections']):
        lines+=['## '+text(section['title']),'',text(section['text']),'']
        if section['gaps']:lines+=['### 数据缺口','']+['- '+text(g) for g in section['gaps']]+['']
        for artifact in entries[i]['charts']:
            lines+=['<!-- 固定附件 '+artifact['version']['id']+' / SHA256 '+artifact['version']['sha256']+' -->']
            if artifact['media_type']=='image/svg+xml':lines+=[artifact['content'].decode('utf-8'),'']
        series=entries[i].get('series')
        if series:
            lines+=['### 逐条数值','',text('单位 '+series['definition']['unit']+'；口径 '+series['definition']['basis']),'','| 标签或绝对时刻 | 精确数值 | 来源记录 |','| --- | --- | --- |']
            for p in series['points']:
                row=[p['label'],p['value'] if p['value'] is not None else '未知',p['record_id']]
                lines+=['| '+' | '.join(text(v).replace('\r\n','\n').replace('\r','\n').replace('\n','<br>') for v in row)+' |']
            lines+=['']
        lines+=['### 固定引用','']
        for source in section['evidence']:
            lines+=['- '+text(source['version']['id']+' / v'+str(source['version']['revision'])+' / SHA256 '+source['version']['sha256']+' / '+source['origin']+' / '+source['evidence_type'])]
        lines+=['']
    lines+=['## 生成依据','',text('报告时点 '+provenance['as_of']),'']+['- '+text(g) for g in provenance['gaps']]+['']
    result='\n'.join(lines).encode('utf-8')
    if len(result)>16*1024*1024:raise Failure(413,'Markdown超过16MiB，未截断或发布部分导出。')
    return result
