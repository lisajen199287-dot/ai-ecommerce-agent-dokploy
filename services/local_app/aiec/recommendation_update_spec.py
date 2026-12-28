"""Fixed-set observations only: no model fitting, parameter search or activation."""
from .store import Failure

RATINGS=('relevant','irrelevant','unrated')
WARNING='仅比较固定实采物料与明确运营核对/操作样本；不代表真实消费者满意度、转化、模型质量或泛化效果，评估不自动发布。'


def known(value):return dict(state='known',value=value)
def ratio(numerator,denominator,reason):
    return dict(state='unknown',value=None,reason=reason) if denominator==0 else known(numerator/denominator)


def observations(ranked,universe,feedback,events,cutoff):
    """Count declared operator labels and matched operator view/selection pairs.

    `in_window` is assigned by the server from the fixed evaluation window.
    Parent views remain in the snapshot even when outside that window, so a
    selection can never invent a view or borrow a different product's exposure.
    """
    if not isinstance(universe,list) or not 1<=len(universe)<=30 or any(not isinstance(v,str) or not v for v in universe) or len(set(universe))!=len(universe):raise Failure(422,'需要1至30个不重复的固定商品标识。')
    if not isinstance(ranked,list) or len(ranked)>30 or any(not isinstance(v,str) or v not in universe for v in ranked) or len(set(ranked))!=len(ranked) or type(cutoff) is not int or not 1<=cutoff<=30:raise Failure(422,'排序、固定商品池或比较截位不同。')
    if not isinstance(feedback,list) or len(feedback)>30 or not isinstance(events,list) or len(events)>1000:raise Failure(413,'固定反馈/行为样本超限，未截断。')
    labels={}
    for row in feedback:
        if not isinstance(row,dict) or set(row)!={'product_id','rating','source'} or not isinstance(row['product_id'],str) or row['product_id'] not in universe or row['product_id'] in labels or row['rating'] not in RATINGS or row['source']!='operator_review':raise Failure(422,'反馈需逐商品唯一的明确运营核对，不能冒充消费者标签。')
        labels[row['product_id']]=row['rating']
    indexed={}
    for event in events:
        if not isinstance(event,dict) or set(event)!={'id','product_id','kind','source','view_id','in_window'} or not isinstance(event['id'],str) or not event['id'] or event['id'] in indexed or not isinstance(event['product_id'],str) or event['product_id'] not in universe or event['kind'] not in ['view','select'] or event['source']!='operator_action' or type(event['in_window']) is not bool or event['kind']=='view' and event['view_id'] is not None or event['kind']=='select' and not isinstance(event['view_id'],str):raise Failure(422,'行为需唯一的明确运营查看/选择记录，不能冒充真实消费者点击或购买。')
        indexed[event['id']]=event
    selected_views=set()
    for event in events:
        if event['kind']=='select':
            parent=indexed.get(event['view_id'])
            if parent is None or parent['kind']!='view' or parent['product_id']!=event['product_id'] or parent['id'] in selected_views:raise Failure(422,'选择需同商品的原查看记录；不能跨商品、重复引用或补造曝光分母。')
            selected_views.add(parent['id'])
    shown=ranked[:cutoff];shown_set=set(shown);rated=[v for v in shown if labels.get(v) in ['relevant','irrelevant']];positive=sum(labels.get(v)=='relevant' for v in shown);positive_total=sum(v=='relevant' for v in labels.values());views=[v for v in events if v['kind']=='view' and v['in_window'] and v['product_id'] in shown_set];selects=[v for v in events if v['kind']=='select' and v['in_window'] and v['product_id'] in shown_set];matched=[v for v in selects if indexed[v['view_id']]['in_window']]
    counts=dict(operator_shown_count=len(shown),operator_rated_shown_count=len(rated),operator_relevant_shown_count=positive,operator_confirmed_relevant_pool_count=positive_total,operator_unrated_or_missing_shown_count=len(shown)-len(rated),operator_missing_label_shown_count=sum(v not in labels for v in shown),operator_view_count=len(views),operator_selection_count=len(selects),operator_matched_selection_count=len(matched),operator_selection_parent_outside_window_count=len(selects)-len(matched))
    values=[dict(key=k,value=known(v),unit='count',numerator=None,denominator=None) for k,v in counts.items()]
    for key,n,d,reason in [
        ('operator_rated_precision_at_k',positive,len(rated),'当前截位内没有已评分运营标签，分母未知，不能记为0。'),
        ('operator_label_coverage_at_k',len(rated),len(shown),'当前截位内没有候选，不能将标签覆盖率记为有效0。'),
        ('operator_confirmed_recall_at_k',positive,positive_total,'固定确认样本没有相关正例分母，不能补造召回率。'),
        ('operator_matched_selection_rate',len(matched),len(views),'窗口内没有所选商品的运营查看分母，不能用跨窗口选择补造。')]:
        values.append(dict(key=key,value=ratio(n,d,reason),unit='ratio',numerator=n,denominator=d))
    values.append(dict(key='consumer_conversion_rate',value=dict(state='not_applicable',value=None,reason='当前只有运营核对和运营操作，不含真实消费者曝光、点击或购买。'),unit='ratio',numerator=None,denominator=None))
    return dict(metrics=values,shown_product_ids=shown,rated_product_ids=rated,known_relevant_pool_product_ids=[k for k,v in labels.items() if v=='relevant'],operator_view_ids=[v['id'] for v in views],operator_selection_ids=[v['id'] for v in selects],matched_selection_ids=[v['id'] for v in matched],model_quality_pass=False,real_consumer_effect_verified=False,automatic_activation=False,warning=WARNING)
