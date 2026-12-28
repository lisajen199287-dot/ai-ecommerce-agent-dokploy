// Keep the visible switcher and deep links in sync. A panel refines a local run.
type Mode = [run: string, label: string, panel?: string];
const modes: Record<string, Mode[]> = {
  '/insights/opportunities': [['difference', '差异化产品方向'], ['supply', '供需模型'], ['score', '新品潜力评分']],
  '/insights/profit': [['local', '利润试算'], ['risk', '风险资讯监控']],
  '/insights/reports': [['local', '数据看板'], ['local', '周期报告', 'reports'], ['local', '智能预警', 'alerts'], ['local', '警报通知', 'notifications']],
  '/insights/competitors': [['marketing', '营销打法简报'], ['local', '监控配置'], ['reviews', '评论分析与原话报告']],
  '/insights/forecast': [['local', '趋势三模型'], ['concepts', 'UGC 概念']],
  '/insights/budget': [['local', '预算试算']],
  '/ads/attribution': [['local', '归因分析']],
  '/ads/scenarios': [['local', '场景触发']],
  '/ads/lookalike': [['local', '种子上传'], ['expand', '相似扩展']],
  '/ads/profiles': [['local', '标签计算'], ['local', '画像与计划', 'profiles'], ['local', '标签知识库', 'knowledge']],
  '/ads/audiences': [['local', '分析圈选'], ['local', '定向包', 'packages']],
  '/ads/copywriting': [['local', '商品卖点'], ['copy', '多风格文案']],
  '/ads/creative': [['local', '商品图处理'], ['templates', '模板库'], ['compose', '图文合成']],
  '/ads/strategies': [['winback', '流失召回策略'], ['repurchase', '会员复购策略'], ['harvest', '爆款收割策略'], ['launch', '新品引爆策略']],
  '/support/semantics': [['meaning', '上下文语义解析'], ['intents', 'NLP 意图分类'], ['extract', '神经实体提取'], ['entities', '实体参考词表']],
  '/support/sentiment': [['local', '情绪检测与轨迹']],
  '/support/analytics': [['local', '对话数据统计']],
  '/support/handoff': [['complex', '复杂问题识别'], ['purchase', '高意向识别'], ['timing', '转接时机']],
  '/support/collaboration': [['handoff', '人工接续'], ['metrics', '人机协同统计']],
  '/support/recommendations': [['content', '商品内容分析'], ['updates', '反馈与版本比较']],
  '/support/replies': [['generate', '个性化生成'], ['evaluate', '回复效果评估'], ['deliver', '多模态回复']],
  '/support/interaction': [['local', '上下文快捷回复']],
  '/support/inbox': [['local', '多轮上下文']],
};

export function workspaceModes(path: string, params: URLSearchParams) {
  const choices = modes[path];
  if (!choices) return [];
  const preview: Mode = ['', path === '/ads/copywriting' ? '文案与编辑预览' : '设计预览'];
  const current = choices.find(([run, , panel]) => run === params.get('run') && panel === params.get('panel'))
    ?? choices.find(([run, , panel]) => run === params.get('run') && !panel) ?? preview;
  return [preview, ...choices].map(mode => {
    const [run, label, panel] = mode;
    const query = new URLSearchParams();
    if (run) query.set('run', run);
    if (panel) query.set('panel', panel);
    const workspace = params.get('workspace');
    if (workspace && run) query.set('workspace', workspace);
    if (path === '/insights/forecast') {
      params.forEach((value, key) => { if (!['run', 'panel', 'workspace'].includes(key)) query.set(key, value); });
    }
    return { label, active: mode === current, route: path + (query.size ? '?' + query : '') };
  });
}
