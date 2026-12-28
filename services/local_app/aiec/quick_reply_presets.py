"""Original interaction presets, with explicit neutral variants for unknown names."""
from uuid import UUID,uuid5
SOURCE='apps/design-workbench/src/interaction-model.ts@96f53bf69dfb57308fc5b1569ddb21d9fb9875381650689624a09ab8c47650fd'
NAMESPACE=UUID('fb49203b-d88d-4d4b-bfb9-bbedca37dc0e')
WORKFLOWS={'draft':'support.draft.review','handoff':'support.handoff.review','collaboration':'support.collaboration.review'}
CONDITIONS=('any','product','stock','order_words','handoff','meaning_question')
VARIABLES=('customer_name','product_name','product_sku','stock_quantity','conversation_id')

def starters():
    rows=[
        ('spec','核对颜色或规格','product','draft','Hi {{customer_name}}, which color or size of the {{product_name}} would you like me to check? I will confirm the exact option before making a promise.'),
        ('stock','核对商品级库存','stock','draft','Hi {{customer_name}}, our demo catalog currently lists {{stock_quantity}} units for {{product_name}} ({{product_sku}}). This is a product-level snapshot. Please tell me your exact option so I can verify availability.'),
        ('order','订单问题交人工核对','order_words','handoff','核对{{conversation_id}}中的订单用词和人工诉求；身份、订单及退款资格仍待核验。打开决策页后再记录原因，不自动发起转接。'),
        ('follow','继续当前接续','handoff','collaboration','打开{{conversation_id}}的当前接续记录，核对接续包、投递结果及人工归属。'),
        ('clarify','请补充需要核对的问题','any','draft','Could you tell me which product or service detail you would like us to check? We will verify the available information before making a commitment.'),
        ('product-without-name','核对商品选项（称呼未知）','product','draft','Which exact option of {{product_name}} would you like us to check? Availability and delivery remain unconfirmed.'),
        ('question','继续核对问题候选','meaning_question','draft','I will check your question against the available information. Could you specify the detail that needs confirmation?'),
    ]
    return [dict(id=str(uuid5(NAMESPACE,k)),label=label,body=body,condition=condition,registered_workflow_id=WORKFLOWS[target],active=True) for k,label,condition,target,body in rows]
