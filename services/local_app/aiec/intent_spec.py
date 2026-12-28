"""Pure fixed intent model specification, shared by API and isolated process."""
VERSIONS={'torch':'2.15.0+cpu','transformers':'5.22.1','tokenizers':'0.23.3','safetensors':'0.8.0'}
HYPOTHESES={
'query':'In the last message, the customer asks for factual information such as an order status or product fact.',
'consultation':'In the last message, the customer asks for advice or an explanation to make a choice.',
'purchase':'In the last message, the customer requests to buy a product or place an order.',
'complaint':'In the last message, the customer expresses dissatisfaction with a problem or requests redress.',
'suggestion':'In the last message, the customer proposes an improvement to a product or service.'}
CUTOFF=.6
WARNING='意图为固定模型分类候选，需人工核对；相对分不是已校准业务概率，不证明事实、购买承诺、身份或渠道执行权限。模型效果与性能优化留待后续独立项目，未自动回复。'
HISTORY=dict(state='unknown',reason='No authorized identity-bound behavioral history supplied.')
