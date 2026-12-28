import { LifecyclePanel } from './workspaces/LifecyclePanel';
import { lifecycleCanRespond, lifecycleNames } from './conversation-lifecycle';
import {account,mayVisit} from './identity';
import {AccountHome} from './components/Account';
import { WorkbenchShell, primaryNav } from './components/WorkbenchShell';
import { Overview } from './components/Overview';
import { startTransition, useLayoutEffect, useEffect, useMemo, useRef, useState, lazy, Suspense, type SetStateAction } from 'react';
import { ArrowLeft, ArrowRight, Check,
  CheckCheck, ChevronRight, ClipboardList, FileText,
  Filter, Inbox, Layers3, MoreHorizontal,
  Package, Search, ShieldCheck, SlidersHorizontal,
  Users, X, AlertCircle, Pencil, Send } from 'lucide-react';
import { Modal, Status, PageHeader, ProductMark } from './components/Shared';
import { initialSupplyRiskState } from './supply-risk-state';
import { initialSelectionState } from './selection-state';

import { addressedObject, navigationIndex, navigationSection, previewTasks, searchNavigation, targetAddress, type NavigationTarget } from './navigation-model';
import { initialProfileState, profileRunCurrent, type ConsumerWorkspaceState } from './profile-state';
import type { AudienceState } from './audience-model';
import { DataSourcesWorkspace } from './workspaces/DataSourcesWorkspace';
import { HandoffDecisionWorkspace, CollaborationWorkspace } from './workspaces/HandoffWorkspaces';
import { initialSupportWorkspace, beginHandoff, handoffContextKey } from './handoff-model';
import { initialReplyWorkspaceState, applyReplyToConversation, emptyReplyDraft, defaultReplySettings, replyContext, replyContextKey } from './reply-model';
import { understandingReviewCurrent, understandingReplyVersions, settingsForUnderstanding, intentNames, emotionNames, type UnderstandingReview } from './understanding-model';
import { initialDataPreparationState } from './data-preparation';
import { initialAudienceState } from './audience-model';
import { initialScenarioState } from './scenario-state';
import { initialBudgetState } from './budget-state';
import { initialForecastState } from './forecast-state';
import { initialCompetitorState } from './competitor-state';
import { initialReportState } from './report-state';
import { restoreReportState } from './report-board';
import { initialLookalikeState } from './lookalike-state';
import uiMap from './product-ui-map.json';
import { initialConversations, initialProfit, products, type Product } from './fixtures';
import { calculateProfit, createReplyDraft, money, appendMessage,
  type Conversation, type ProfitInputs } from './model';

import {groups as marketGroups} from './market';
const MarketWorkspace = lazy(() => import('./workspaces/MarketWorkspace'));
const LocalConceptRuntime = lazy(() => import('./workspaces/LocalConceptRuntime').then(module => ({ default: module.LocalConceptRuntime })));
const LocalProfitRuntime = lazy(() => import('./workspaces/LocalProfitRuntime').then(module => ({ default: module.LocalProfitRuntime })));
const LocalForecastRuntime = lazy(() => import('./workspaces/LocalForecastRuntime').then(module => ({ default: module.LocalForecastRuntime })));
const SupplyRiskWorkspace = lazy(() => import('./workspaces/SupplyRiskWorkspace').then(module => ({ default: module.SupplyRiskWorkspace })));
const SelectionWorkspace = lazy(() => import('./workspaces/SelectionWorkspace').then(module => ({ default: module.SelectionWorkspace })));
const GuidedStrategies = lazy(() => import('./workspaces/GuidedStrategies'));

const ScenarioWorkspace = lazy(() => import('./workspaces/ScenarioWorkspace').then(module => ({ default: module.ScenarioWorkspace })));
const AttributionWorkspace = lazy(() => import('./workspaces/AttributionWorkspace').then(module => ({ default: module.AttributionWorkspace })));
const ReportWorkspace = lazy(() => import('./workspaces/ReportWorkspace').then(module => ({ default: module.ReportWorkspace })));
const LocalReportRuntime = lazy(() => import('./workspaces/LocalReportRuntime').then(module => ({ default: module.LocalReportRuntime })));
const LocalAlertsRuntime = lazy(() => import('./workspaces/LocalAlertsRuntime').then(m => ({default:m.LocalAlertsRuntime})));
const LocalNotificationsRuntime = lazy(() => import('./workspaces/LocalNotificationsRuntime').then(m => ({default:m.LocalNotificationsRuntime})));
const LocalSupplyRiskRuntime = lazy(() => import('./workspaces/LocalSupplyRiskRuntime').then(m => ({default:m.LocalSupplyRiskRuntime})));
const LocalProductPotentialRuntime = lazy(() => import('./workspaces/LocalProductPotentialRuntime').then(m => ({default:m.LocalProductPotentialRuntime})));
const LocalSupplyDemandRuntime = lazy(() => import('./workspaces/LocalSupplyDemandRuntime').then(m => ({default:m.LocalSupplyDemandRuntime})));
const LocalWinbackRuntime=lazy(()=>import('./workspaces/LocalWinbackRuntime').then(m=>({default:m.LocalWinbackRuntime})));
const LocalRepurchaseRuntime=lazy(()=>import('./workspaces/LocalRepurchaseRuntime').then(m=>({default:m.LocalRepurchaseRuntime})));
const LocalHarvestRuntime=lazy(()=>import('./workspaces/LocalHarvestRuntime').then(m=>({default:m.LocalHarvestRuntime})));
const LocalLaunchRuntime=lazy(()=>import('./workspaces/LocalLaunchRuntime').then(m=>({default:m.LocalLaunchRuntime})));
const LocalMarketingRuntime=lazy(()=>import('./workspaces/LocalMarketingRuntime').then(m=>({default:m.LocalMarketingRuntime})));
const LocalDifferentiationRuntime=lazy(()=>import('./workspaces/LocalDifferentiationRuntime').then(m=>({default:m.LocalDifferentiationRuntime})));
const LocalDashboardRuntime = lazy(() => import('./workspaces/LocalDashboardRuntime').then(module => ({ default: module.LocalDashboardRuntime })));
const CompetitorWorkspace = lazy(() => import('./workspaces/CompetitorWorkspace').then(module => ({ default: module.CompetitorWorkspace })));
const ForecastWorkspace = lazy(() => import('./workspaces/ForecastWorkspace').then(module => ({ default: module.ForecastWorkspace })));
const BudgetWorkspace = lazy(() => import('./workspaces/BudgetWorkspace').then(module => ({ default: module.BudgetWorkspace })));
const LocalBudgetRuntime = lazy(() => import('./workspaces/LocalBudgetRuntime').then(module => ({ default: module.LocalBudgetRuntime })));
const LocalSeedRuntime = lazy(() => import('./workspaces/LocalSeedRuntime').then(module => ({ default: module.LocalSeedRuntime })));
const LocalLookalikeRuntime = lazy(() => import('./workspaces/LocalLookalikeRuntime').then(module => ({ default: module.LocalLookalikeRuntime })));
const LocalSupportRuntime = lazy(() => import('./workspaces/LocalSupportRuntime').then(module => ({ default: module.LocalSupportRuntime })));
const LocalEntityCatalogRuntime = lazy(() => import('./workspaces/LocalEntityCatalogRuntime').then(m => ({ default: m.LocalEntityCatalogRuntime })));
const LocalEmotionRuntime = lazy(() => import('./workspaces/LocalEmotionRuntime').then(m => ({ default: m.LocalEmotionRuntime })));
const LocalQuickReplyRuntime = lazy(() => import('./workspaces/LocalQuickReplyRuntime').then(m => ({ default: m.LocalQuickReplyRuntime })));
const LocalReplyGenerationRuntime = lazy(() => import('./workspaces/LocalReplyGenerationRuntime').then(m => ({ default: m.LocalReplyGenerationRuntime })));
const LocalReplyDeliveryRuntime = lazy(() => import('./workspaces/LocalReplyDeliveryRuntime').then(m => ({ default: m.LocalReplyDeliveryRuntime })));
const LocalHandoffRuntime=lazy(()=>import('./workspaces/LocalHandoffRuntime').then(m=>({default:m.LocalHandoffRuntime})));
const LocalHandoffTimingRuntime=lazy(()=>import('./workspaces/LocalHandoffTimingRuntime').then(m=>({default:m.LocalHandoffTimingRuntime})));
const LocalPurchaseIntentRuntime=lazy(()=>import('./workspaces/LocalPurchaseIntentRuntime').then(m=>({default:m.LocalPurchaseIntentRuntime})));
const LocalComplexIssueRuntime=lazy(()=>import('./workspaces/LocalComplexIssueRuntime').then(m=>({default:m.LocalComplexIssueRuntime})));
const LocalAttributionRuntime=lazy(()=>import('./workspaces/LocalAttributionRuntime').then(m=>({default:m.LocalAttributionRuntime})));
const LocalServiceMetricsRuntime=lazy(()=>import('./workspaces/LocalServiceMetricsRuntime').then(m=>({default:m.LocalServiceMetricsRuntime})));
const LocalCollaborationMetricsRuntime=lazy(()=>import('./workspaces/LocalCollaborationMetricsRuntime').then(m=>({default:m.LocalCollaborationMetricsRuntime})));
const LocalMeaningRuntime = lazy(() => import('./workspaces/LocalMeaningRuntime').then(m => ({ default: m.LocalMeaningRuntime })));
const LocalIntentClassificationRuntime = lazy(() => import('./workspaces/LocalIntentClassificationRuntime').then(m => ({default:m.LocalIntentClassificationRuntime})));
const LocalEntityExtractionRuntime=lazy(()=>import('./workspaces/LocalEntityExtractionRuntime').then(m=>({default:m.LocalEntityExtractionRuntime})));
const LocalScenarioRuntime = lazy(() => import('./workspaces/LocalScenarioRuntime').then(module => ({ default: module.LocalScenarioRuntime })));
const LookalikeWorkspace = lazy(() => import('./workspaces/LookalikeWorkspace').then(module => ({ default: module.LookalikeWorkspace })));
const ProfileWorkspace = lazy(() => import('./workspaces/ProfileWorkspace').then(module => ({ default: module.ProfileWorkspace })));
const GuidedCreative = lazy(() => import('./workspaces/GuidedCreative'));
const GuidedCopy = lazy(() => import('./workspaces/GuidedCopy'));
const LocalCopyRuntime = lazy(() => import('./workspaces/LocalCopyRuntime').then(module => ({ default: module.LocalCopyRuntime })));
const LocalSellingPointRuntime = lazy(() => import('./workspaces/LocalSellingPointRuntime').then(module => ({ default: module.LocalSellingPointRuntime })));
const LocalCompetitorRuntime = lazy(() => import('./workspaces/LocalCompetitorRuntime').then(module => ({ default: module.LocalCompetitorRuntime })));
const MemberWorkspace = lazy(() => import('./workspaces/MemberWorkspace'));
const LocalTagRuntime = lazy(() => import('./workspaces/LocalTagRuntime').then(module => ({ default: module.LocalTagRuntime })));
const LocalProfileRuntime = lazy(() => import('./workspaces/LocalProfileRuntime').then(module => ({ default: module.LocalProfileRuntime })));
const LocalTagKnowledgeRuntime = lazy(() => import('./workspaces/LocalTagKnowledgeRuntime').then(m => ({ default: m.LocalTagKnowledgeRuntime })));
const SceneTargeting = lazy(() => import('./workspaces/SceneTargeting'));
const GrowthWorkspace = lazy(() => import('./workspaces/GrowthWorkspace'));
const TargetingWorkspace = lazy(() => import('./workspaces/TargetingWorkspace'));
const LocalAudienceRuntime = lazy(() => import('./workspaces/LocalAudienceRuntime').then(module => ({ default: module.LocalAudienceRuntime })));
const LocalPackageRuntime = lazy(() => import('./workspaces/LocalPackageRuntime').then(m => ({ default: m.LocalPackageRuntime })));
const LocalImageRuntime = lazy(() => import('./workspaces/LocalImageRuntime').then(m => ({ default: m.LocalImageRuntime })));
const LocalTemplateRuntime = lazy(() => import('./workspaces/LocalTemplateRuntime').then(m => ({ default: m.LocalTemplateRuntime })));
const LocalComposeRuntime = lazy(() => import('./workspaces/LocalComposeRuntime').then(m => ({ default: m.LocalComposeRuntime })));
const AudienceBuilder = lazy(() => import('./workspaces/AudienceBuilder').then(module => ({ default: module.AudienceBuilder })));
const ReplyWorkbench = lazy(() => import('./workspaces/ReplyWorkbench').then(module => ({ default: module.ReplyWorkbench })));
const LocalReplyEvaluationRuntime = lazy(() => import('./workspaces/LocalReplyEvaluationRuntime').then(module => ({ default: module.LocalReplyEvaluationRuntime })));
const UnderstandingWorkspaces = lazy(() => import('./workspaces/UnderstandingWorkspaces').then(module => ({ default: module.UnderstandingWorkspaces })));
const ServiceAnalyticsWorkspace = lazy(() => import('./workspaces/ServiceAnalyticsWorkspace').then(module => ({ default: module.ServiceAnalyticsWorkspace })));
const LocalContentRecommendationRuntime = lazy(() => import('./workspaces/LocalContentRecommendationRuntime').then(m => ({default:m.LocalContentRecommendationRuntime})));
const LocalRecommendationUpdateRuntime = lazy(() => import('./workspaces/LocalRecommendationUpdateRuntime').then(m => ({default:m.LocalRecommendationUpdateRuntime})));
const LocalReviewAnalysisRuntime=lazy(()=>import('./workspaces/LocalReviewAnalysisRuntime').then(m=>({default:m.LocalReviewAnalysisRuntime})));
const RecommendationWorkspace = lazy(() => import('./workspaces/RecommendationWorkspace').then(module => ({ default: module.RecommendationWorkspace })));
const InteractionWorkspace = lazy(() => import('./workspaces/InteractionWorkspace').then(module => ({ default: module.InteractionWorkspace })));

const DataIntegration = lazy(() => import('./workspaces/DataIntegration'));
const integrationPage = { key: 'data-integration', module: 'ads', title: '多维数据整合', route: '/ads/integration', primary_role: '接入用户数据、配置数据源、数据标准化、去重和补全' };
import {careGroups,careAddress} from './care';
const CareDesk=lazy(()=>import('./workspaces/CareDesk'));
const pages = [integrationPage, ...uiMap.screens.map(item => careGroups[item.route] ? {...item,title:careGroups[item.route].title,primary_role:careGroups[item.route].desc} : marketGroups[item.route] ? {...item,title:marketGroups[item.route].title,primary_role:marketGroups[item.route].desc} : item.route === '/ads/attribution'
  ? { ...item, title: '效果监测优化', primary_role: '多模型归因分析' }
  : item.route === '/ads/copywriting' ? { ...item, title:'AI 文案生成', primary_role:'卖点提取、多风格文案生成、广告违禁词检测' }
  : item.route === '/ads/creative' ? { ...item, title:'AI 图文创意生成', primary_role:'商品智能抠图、创意模板知识库、图文一键合成' } : item)];
type Screen = typeof uiMap.screens[number];
const ownershipNames = { assistant: '待回复', pending: '待人工接管', human: '人工处理中' };

function App() {
  const readHash = () => location.hash.slice(1) || '/';
  const [address, setAddress] = useState(readHash);
  const requestedAddress=careAddress(address);
  const allowed=mayVisit(requestedAddress);
  const [path, rawQuery = ''] = (allowed?requestedAddress:account?.role==='support'?'/support/inbox':'/').split('?');
  useEffect(()=>{if(!allowed)location.replace('#'+path)},[allowed,path,address]);
  const params = new URLSearchParams(rawQuery);
  const lastRoutes = useRef<Record<string, string>>({});
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchText, setSearchText] = useState('');
  const [toast, setToast] = useState('');
  const [compare, setCompare] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const [profitProduct, setProfitSource] = useState<Product | null>(null);
  const [profitInput, setProfitInput] = useState(initialProfit);
  const [savedProfit, setSavedProfit] = useState<{ name: string; margin: number; profit: number }[]>([]);
  const [profitAttempted, setProfitAttempted] = useState(false);
  const [supportState, setSupportState] = useState(() => initialSupportWorkspace(initialConversations, products));
  const conversations = supportState.conversations;
  const setConversations = (change: Conversation[] | ((current: Conversation[]) => Conversation[])) => setSupportState(value => ({ ...value, conversations: typeof change === 'function' ? change(value.conversations) : change }));
  const [conversationId, setConversationId] = useState(() => initialConversations.find(item => item.id === addressedObject(readHash(), 'conversation'))?.id || 'CS-1048');
  const [handoffOpen, setHandoffOpen] = useState(false);
  const [handoffReason, setHandoffReason] = useState('顾客要求人工核验');
  const [sendPreview, setSendPreview] = useState(false);
  const [brief, setBrief] = useState<Screen | null>(null);
  const [supplyRiskState, setSupplyRiskState] = useState(() => structuredClone(initialSupplyRiskState));
  const [selectionState, setSelectionState] = useState(() => structuredClone(initialSelectionState));
  const [dataState, setDataState] = useState('ready');
  const [consumerWorkspace, setConsumerWorkspace] = useState<ConsumerWorkspaceState>(() => ({ profiles: structuredClone(initialProfileState), audience: structuredClone(initialAudienceState) }));
  const audienceState = consumerWorkspace.audience;
  const setAudienceState = (change: SetStateAction<AudienceState>) => setConsumerWorkspace(current => ({ ...current, audience: typeof change === 'function' ? change(current.audience) : change }));
  const linkedProfileRun = consumerWorkspace.profiles.runs.find(run => run.id === audienceState.source?.provenance?.runId);
  const audienceSourceCurrent = !audienceState.source?.provenance || !!linkedProfileRun && profileRunCurrent(consumerWorkspace.profiles, linkedProfileRun);
  const [scenarioState, setScenarioState] = useState(() => structuredClone(initialScenarioState));
  const [budgetState, setBudgetState] = useState(() => structuredClone(initialBudgetState));
  const [reportState, setReportState] = useState(() => { const initial = structuredClone(initialReportState); try { return restoreReportState(initial, window.localStorage); } catch { return { ...initial, loadMessage: '本机存储不可访问，当前使用内存。' }; } });
  const [competitorState, setCompetitorState] = useState(() => structuredClone(initialCompetitorState));
  const [forecastState, setForecastState] = useState(() => structuredClone(initialForecastState));
  const [lookalikeState, setLookalikeState] = useState(() => structuredClone(initialLookalikeState));
  const [dataPreparationState, setDataPreparationState] = useState(initialDataPreparationState);
  const [replyWorkspaceState, setReplyWorkspaceState] = useState(initialReplyWorkspaceState);

  useEffect(() => {
    const onHash = () => {
      const next = readHash(), id = addressedObject(next, 'conversation');
      startTransition(() => {
        if (initialConversations.some(item => item.id === id)) setConversationId(id!);
        setAddress(next);
      });
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(() => { lastRoutes.current[path] = address; }, [path, address]);
  const view = path + '?' + (params.get('run') || '') + '&' + (params.get('panel') || '');
  const previousView = useRef(view);
  useLayoutEffect(() => {
    if (previousView.current === view) return;
    previousView.current = view;
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
    if (!document.querySelector('dialog[open]')) {
      document.getElementById('main-content')?.focus({ preventScroll: true });
    }
  }, [view]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (account?.role!=='support' && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault(); setSearchOpen(open => !open);
      }
    };
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timeout = setTimeout(() => setToast(''), 6000); return () => clearTimeout(timeout);
  }, [toast]);

  const go = (target: string, restore = true) => {
    let destination = restore && !target.startsWith('/support/') && !target.startsWith('/insights/') && target !== '/ads/profiles' && target !== '/ads/audiences' && target !== '/ads/lookalike' && target !== '/ads/scenarios' && target !== '/ads/strategies' && !target.includes('?') ? lastRoutes.current[target] || target : target;
    if (careGroups[target.split('?')[0]] && careGroups[path] && params.get('demo')==='1' && !target.includes('demo=')) destination += (destination.includes('?')?'&':'?')+'demo=1';
    location.hash = destination;
  };
  const openTarget = (target: NavigationTarget) => {
    if (target.kind === 'page') { go(target.route); return; }
    if (target.kind === 'conversation') setConversationId(target.id);
    // Search and task objects use sample IDs. A previous local run cannot display them.
    const previous = targetAddress(target, lastRoutes.current);
    const destination = new URLSearchParams(previous.split('?')[1]).has('run') ? targetAddress(target) : previous;
    go(destination, false);
    if (destination.split('?')[0] === path) requestAnimationFrame(() => { if (!document.querySelector('dialog[open]')) document.getElementById('main-content')?.focus(); });
  };
  const updateQuery = (key: string, value: string, push = false) => {
    const next = new URLSearchParams(rawQuery);
    if (value) next.set(key, value); else next.delete(key);
    const target = path + (next.size ? '?' + next.toString() : '');
    if (push) location.hash = target;
    else { history.replaceState(null, '', '#' + target); setAddress(target); }
  };
  const activeNav = navigationSection(path, pages);
  const screen = uiMap.screens.find(item => item.route === path);
  const sectionLabel = path === '/tasks' ? '任务中心' : primaryNav.find(item => item.key === activeNav)?.title || '工作区';
  const productQuery = (params.get('q') || '').toLowerCase();
  const category = params.get('category') || '全部品类';
  const sort = params.get('sort') || 'opportunity';
  const shownProducts = products.filter(item => (!productQuery || `${item.name} ${item.english} ${item.sku}`.toLowerCase().includes(productQuery))
    && (category === '全部品类' || item.category === category))
    .sort((a, b) => sort === 'growth' ? b.growth - a.growth : sort === 'price' ? a.price - b.price : b.orders - a.orders);
  const selectedProduct = products.find(item => item.id === params.get('product'));
  const missingConversation = path === '/support/inbox' && params.has('conversation') && !conversations.some(item => item.id === params.get('conversation'));


  const conversation = conversations.find(item => item.id === conversationId)!;
  const conversationProduct = products.find(item => item.id === conversation.productId)!;
  const replyReviewVersions = understandingReplyVersions(supportState.understanding, conversation, conversationProduct);
  const useUnderstandingInReply = (candidate: UnderstandingReview): string | null => {
    const review = supportState.understanding.reviews.find(item => item.id === candidate.id);
    if (!review || !understandingReviewCurrent(supportState.understanding, review, conversation, conversationProduct) || review.messageId !== conversation.messages.filter(item => item.from === 'customer').at(-1)?.id) return '先核对最新顾客消息的当前版本；历史情绪不用于当前回复。';
    if (conversation.ownership !== 'assistant') return '会话已进入人工流程，自动回复准备保持停止。';
    if (supportState.understanding.uses.length >= 30) return '本轮最多保留30条核对使用记录。';
    const previous = replyWorkspaceState.drafts[conversation.id] || emptyReplyDraft(), nextSettings = settingsForUnderstanding(previous.settings, review);
    const sourceContextKey = replyContextKey(replyContext(conversation, conversationProduct, replyReviewVersions));
    const observation = { id: review.id, number: review.number, messageId: review.messageId, ruleVersion: supportState.understanding.runs.find(item => item.id === review.runId)!.ruleVersion, modelVersion: null, intent: review.draft.intents.map(item => intentNames[item]).join('、'), emotion: emotionNames[review.draft.emotion], conditions: review.draft.conditions, questions: review.draft.questions, sourceContextKey };
    setReplyWorkspaceState(value => ({ ...value, drafts: { ...value.drafts, [conversation.id]: { ...previous, settings: nextSettings, observation, sourceKey: null, acknowledged: false } } }));
    setSupportState(value => ({ ...value, understanding: { ...value.understanding, uses: [...value.understanding.uses, { id: crypto.randomUUID(), reviewId: review.id, target: 'reply', at: new Date().toISOString(), previousSettings: structuredClone(previous.settings), nextSettings: structuredClone(nextSettings) }] } }));
    go('/support/replies'); return null;
  };
  const openUnderstandingHandoff = (candidate: UnderstandingReview): string | null => {
    const review = supportState.understanding.reviews.find(item => item.id === candidate.id);
    if (!review || !understandingReviewCurrent(supportState.understanding, review, conversation, conversationProduct)) return '原话或人工核对版本已变化，请重新核对。';
    if (supportState.understanding.uses.length >= 30) return '本轮最多保留30条核对使用记录。';
    setSupportState(value => ({ ...value, understanding: { ...value.understanding, followupReviewIds: { ...value.understanding.followupReviewIds, [conversation.id]: review.id }, uses: [...value.understanding.uses, { id: crypto.randomUUID(), reviewId: review.id, target: 'handoff', at: new Date().toISOString() }] } }));
    go('/support/handoff'); return null;
  };
  const selectedHandoffCase = supportState.handoff.cases.find(item => item.id === supportState.handoff.selectedCaseId) || supportState.handoff.cases.at(-1);
  const collaborationConversation = conversations.find(item => item.id === selectedHandoffCase?.conversationId) || conversation;
  const collaborationProduct = products.find(item => item.id === collaborationConversation.productId)!;
  const openHandoffCase = (id: string) => { const item = supportState.handoff.cases.find(row => row.id === id); if (!item) return; setSupportState(value => ({ ...value, handoff: { ...value.handoff, selectedCaseId: id, view: 'queue' } })); setConversationId(item.conversationId); go('/support/collaboration'); };
  const appendSampleMessage = (id: string, text: string) => { const message = { id: crypto.randomUUID(), from: 'customer' as const, text, time: '样例', occurredAt: new Date().toISOString() }; setConversations(items => items.map(item => item.id === id ? appendMessage(item, message) : item)); setToast('已添加虚构消息，旧检查与接续包保留；待用内容需重新核对。'); };
  const profit = useMemo(() => calculateProfit(profitInput), [profitInput]);
  const mutateConversation = (change: (item: Conversation) => Conversation) =>
    setConversations(items => items.map(item => item.id === conversationId ? change(item) : item));
  const setProfitProduct = (product: Product) => {
    setSupplyRiskState(state => ({ ...state, view: 'profit', feedback: { error: '', success: '' } }));
    setProfitSource(product);
    setProfitInput({ ...initialProfit, price: product.price.toFixed(2), purchase: product.purchase.toFixed(2), shipping: product.shipping.toFixed(2) });
    setProfitAttempted(false); go('/insights/profit?fromProduct=1', false);
  };
  const toggleCompare = (id: string) => setCompare(ids => ids.includes(id) ? ids.filter(item => item !== id) : ids.length < 3 ? [...ids, id] : ids);
  const openProduct = (id: string) => updateQuery('product', id, true);

  function Dashboard() {
    const openOverviewPage = (route: string) => {

      if (route === '/insights/opportunities') setSelectionState(state => ({ ...state, view: 'catalog' }));
      go(route==='/insights/opportunities'?route+'?catalog=1':route, false);
    };
    return <Overview go={openOverviewPage} count={tasks.length} conversationCount={conversations.length}
      onProfit={setProfitProduct}
      onConversation={() => openTarget({ kind: 'conversation', id: 'CS-1042' })}
      onProduct={id => openTarget({ kind: 'product', id })} />;
  }

  function Opportunities() {
    const unavailable = dataState !== 'ready';
    const messages: Record<string, [string, string, string]> = {
      empty: ['当前条件下没有商品', '尝试清除关键词或扩大品类范围，已选比较项会保留。', '清除筛选'],
      not_connected: ['商品数据尚未接入', '先确认数据来源与读取范围，再同步商品。当前不会显示推算销量。', '查看渠道准备'],
      forbidden: ['当前身份不能查看此数据', '需要相应店铺的数据查看权限。筛选条件已保留。', '查看权限说明'],
      failed: ['这次商品读取未完成', '连接未返回有效结果，筛选条件和比较项已保留，可以重新尝试。', '重新尝试'],
    };
    return <Suspense fallback={<p role="status">正在打开选品研究…</p>}><SelectionWorkspace state={selectionState} setState={setSelectionState} requestedProductId={params.get('product')} onClearProduct={() => updateQuery('product', '')} onConnections={() => go('/data/connections')}
      header={<PageHeader title="商品机会" eyebrow="市场洞察 / 机会与新品" description="先看同一市场和时间窗口，再比较机会与成本。" action={<button className="button primary" onClick={() => compare.length >= 2 ? setComparing(true) : setToast('先选择至少2个商品，再开始比较。')}><Layers3 size={16} />比较商品{compare.length > 0 && <span className="button-count">{compare.length}</span>}</button>} />}>
      <div className="scope-toolbar"><div><span className="scope-label">市场</span><strong>美国</strong></div><div><span className="scope-label">观察窗口</span><strong>近7天</strong></div><div><span className="scope-label">计价币种</span><strong>USD</strong></div><div className="toolbar-tail"><ShieldCheck size={15} />演示数据，不参与经营决策</div></div>
      <div className="filter-toolbar"><label className="search-field"><Search size={17} aria-hidden="true" /><input aria-label="搜索商品" placeholder="搜索商品名称或SKU" value={params.get('q') || ''} onChange={event => updateQuery('q', event.target.value)} /></label>
        <label className="select-field"><span className="sr-only">商品品类</span><select value={category} onChange={event => updateQuery('category', event.target.value)}><option>全部品类</option><option>户外露营</option><option>家居收纳</option></select></label>
        <button className="button quiet" onClick={() => setToast('可按商品名称、SKU和品类筛选；排序会保留已选比较项。')}><Filter size={15} />筛选说明</button>
        <label className="select-field sort-field"><span className="sr-only">商品排序</span><select value={sort} onChange={event => updateQuery('sort', event.target.value)}><option value="opportunity">按样本销量</option><option value="growth">增长率从高到低</option><option value="price">价格从低到高</option></select></label>
      </div>
      <div className="list-caption"><span>{unavailable ? '数据状态' : `${shownProducts.length}个商品`}</span><label>预览状态<select aria-label="商品数据预览状态" value={dataState} onChange={event => setDataState(event.target.value)}><option value="ready">有数据</option><option value="empty">无结果</option><option value="not_connected">未接入</option><option value="forbidden">权限不足</option><option value="failed">连接失败</option></select></label></div>
      {selectedProduct && !unavailable && !shownProducts.some(item => item.id === selectedProduct.id) && <p className="evidence-note" role="status" data-filtered-product>当前详情商品不在当前筛选结果中；已保留列表条件，可修改筛选或收起详情。</p>}
      <div className="opportunity-layout">
        <section className="product-results" aria-label="商品结果">
          {unavailable ? <div className="empty-state"><div className="empty-icon"><Package size={30} /></div><h2>{messages[dataState][0]}</h2><p>{messages[dataState][1]}</p><button className="button secondary" onClick={() => {
            if (dataState === 'not_connected') go('/data/connections');
            else if (dataState === 'forbidden') setToast('演示空间没有真实账户权限；此处不会扩大访问范围。');
            else { setDataState('ready'); if (dataState === 'empty') { const next = new URLSearchParams(rawQuery); next.delete('q'); next.delete('category'); const target = path + (next.size ? '?' + next : ''); history.replaceState(null, '', '#' + target); setAddress(target); } }
          }}>{messages[dataState][2]}</button></div> : shownProducts.length ? <>
            <table className="product-table"><thead><tr><th className="select-column"><span className="sr-only">加入比较</span></th><th>商品</th><th>近7天样本销量</th><th>增长率</th><th>研究状态</th><th><span className="sr-only">查看</span></th></tr></thead><tbody>{shownProducts.map(product => <tr key={product.id} className={selectedProduct?.id === product.id ? 'selected-row' : ''}>
              <td><input type="checkbox" aria-label={`比较${product.name}`} checked={compare.includes(product.id)} onChange={() => toggleCompare(product.id)} /></td><td><button className="product-cell" onClick={() => openProduct(product.id)} aria-expanded={selectedProduct?.id === product.id}><ProductMark product={product} /><span><strong>{product.name}</strong><small>{product.sku} / {product.category}</small><span className="compact-price">{money(product.price)}</span></span></button></td>
              <td className="numeric"><strong>{product.orders.toLocaleString()}</strong><MiniTrend rising={product.growth > 0} /></td><td className={`numeric ${product.growth > 0 ? 'positive' : 'muted'}`}>{product.growth > 0 ? '+' : ''}{product.growth.toFixed(1)}%</td><td><Status tone={product.status.includes('成本') ? 'attention' : 'neutral'}>{product.status}</Status></td><td><button className="icon-button" aria-label={`查看${product.name}`} onClick={() => openProduct(product.id)}><ChevronRight size={17} /></button></td>
            </tr>)}</tbody></table>
            <div className="table-footnote"><span>销量、增长与价格均为独立演示样本</span><span>显示1–{shownProducts.length}项</span></div>
          </> : <div className="empty-state"><Search size={30} /><h2>没有符合条件的商品</h2><p>已保留比较项。清除关键词或切换品类后再试。</p><button className="button secondary" onClick={() => { updateQuery('q', ''); }}>清除关键词</button></div>}
        </section>
        {selectedProduct && <Modal title="商品详情" onClose={() => updateQuery('product', '')}>
          <div className="product-detail"><ProductMark product={selectedProduct} large /><h2>{selectedProduct.name}</h2><p className="muted">{selectedProduct.sku}</p><p>{selectedProduct.description}</p><dl className="detail-facts"><div><dt>样本售价</dt><dd>{money(selectedProduct.price)}</dd></div><div><dt>竞争观察</dt><dd>{selectedProduct.competition}</dd></div><div><dt>库存</dt><dd>{selectedProduct.stock === null ? '待核验' : selectedProduct.stock === 0 ? '缺货' : `${selectedProduct.stock}件`}</dd></div></dl><div className="evidence-note"><ShieldCheck size={16} /><span>当前为虚构商品样本。真实经营时需核对来源、统计窗口及规格库存。</span></div><button className="button primary full-width" onClick={() => setProfitProduct(selectedProduct)}>测算利润<ArrowRight size={16} /></button><button className="button secondary full-width" onClick={() => go('/ads/strategies?product='+encodeURIComponent(selectedProduct.id),false)}>生成营销策略</button></div>
        </Modal>}
      </div>
      {compare.length > 0 && <div className="compare-tray"><span><strong>{compare.length}</strong> 个已选商品<span className="muted">最多3个</span></span><div>{compare.map(id => <button key={id} className="comparison-chip" onClick={() => toggleCompare(id)}>{products.find(item => item.id === id)!.name}<X size={13} aria-label="移除" /></button>)}</div><button className="button primary" disabled={compare.length < 2} onClick={() => setComparing(true)}>开始比较</button><button className="icon-button" aria-label="清空比较项" onClick={() => setCompare([])}><X size={17} /></button></div>}
    </SelectionWorkspace></Suspense>;
  }

  function Profit() {
    const source = params.get('run') ? null : profitProduct;
    const fieldLabels: [keyof ProfitInputs, string, string][] = [['price', '销售单价', 'USD'], ['purchase', '采购成本', 'USD / 件'], ['shipping', '物流成本', 'USD / 件'], ['feePercent', '平台费率', '%'], ['advertising', '单件投放成本', 'USD / 件'], ['tax', '单件税费', 'USD / 件']];
    return <Suspense fallback={<p role="status">正在打开利润与风险工作区…</p>}><SupplyRiskWorkspace state={supplyRiskState} setState={setSupplyRiskState} onConnections={() => go('/data/connections')}
      header={<PageHeader title="利润测算" eyebrow="市场洞察 / 利润与供应链" description={source
        ? `基于 ${source.name}（${source.sku}）的演示数据试算，不会调整广告预算。`
        : '把成本、费用和假设放在一起。测算结果不会自动调整广告预算。'}
        action={<button className="button secondary" onClick={() => source
          ? openTarget({ kind: 'product', id: source.id }) : go('/insights/opportunities')}>
          <ArrowLeft size={15} />回到商品
        </button>} />}>

      {params.get('run') === 'local' ? <LocalProfitRuntime requestedDataset={params.get('dataset')} /> : <><div className="profit-layout"><section className="profit-form"><div className="section-heading"><h2>单件经营假设</h2><Status>USD</Status></div><p className="muted">以下为演示假设，尚不包含汇率或未提供的税务成本。</p><div className="field-grid">{fieldLabels.map(([key, label, unit]) => <label className="form-field" key={key}>{label}<span className="input-unit"><input id={`profit-${key}`} inputMode="decimal" type="number" min="0" step="0.01" value={profitInput[key]} aria-invalid={profitAttempted && !!profit.errors[key]} aria-describedby={profitAttempted && profit.errors[key] ? `error-${key}` : undefined} onChange={event => setProfitInput(input => ({ ...input, [key]: event.target.value }))} /><span>{unit}</span></span>{profitAttempted && profit.errors[key] && <small className="field-error" id={`error-${key}`}>{profit.errors[key]}</small>}</label>)}</div><div className="form-footer"><span>离开页面后输入仍会保留</span><button className="button primary" onClick={() => { setProfitAttempted(true); if (!profit.result) { setToast('请修正已标出的成本参数，再保存方案。'); requestAnimationFrame(() => document.getElementById(`profit-${Object.keys(profit.errors)[0]}`)?.focus()); return; } setSavedProfit(items => [...items, { name: `测算方案${items.length + 1}`, profit: profit.result!.profit, margin: profit.result!.margin }]); setToast('测算方案已保存在本地预览，未写入任何平台。'); }}>保存测算方案</button></div></section>
        <aside className="profit-result"><div className="section-heading"><h2>测算结果</h2><span>单件 / USD</span></div>{profit.result ? <><p className="result-label">预计单件利润</p><div className={`profit-number ${profit.result.profit < 0 ? 'negative' : ''}`}>{money(profit.result.profit)}</div><p className="margin-label">利润率 <strong>{profit.result.margin.toFixed(1)}%</strong></p><div className="cost-breakdown">{[['采购成本', profit.result.purchase], ['物流成本', profit.result.shipping], ['平台费用', profit.result.platformFee], ['投放与税费', profit.result.advertising + profit.result.tax]].map(([label, amount]) => <div key={String(label)}><span>{label}</span><strong>{money(Number(amount))}</strong></div>)}<div className="cost-total"><span>成本合计</span><strong>{money(profit.result.totalCost)}</strong></div></div><div className={`result-guidance ${profit.result.profit < 0 ? 'is-warning' : ''}`}><AlertCircle size={18} /><p>{profit.result.profit < 0 ? '当前假设下存在亏损。先核对成本或调整售价，再考虑投放。' : `在其他假设不变时，单件投放成本不超过${money(profit.result.breakEvenAdCost)}时才有非负利润空间。`}</p></div></> : <div className="empty-state compact-empty"><AlertCircle size={28} /><h3>还不能给出有效测算</h3><p>请补齐销售单价与各项成本。未填写的成本不会被当成0。</p></div>}</aside></div>
      {savedProfit.length > 0 && <section className="saved-scenarios"><h2>已保存的测算方案</h2>{savedProfit.map(item => <div key={item.name}><strong>{item.name}</strong><span>单件利润 {money(item.profit)}</span><span>利润率 {item.margin.toFixed(1)}%</span><Status>本地预览</Status></div>)}</section>}
    </>}
    </SupplyRiskWorkspace></Suspense>;
  }

  function Support() {
    return <><PageHeader title="会话收件箱" eyebrow="智能客服 / 会话收件箱" description="在同一处处理消息、商品事实与人工协作。" action={<div className="support-header-actions"><Status tone="attention">Zendesk消息授权待完成</Status><button className="button secondary" onClick={() => go('/support/replies')}>打开回复工作区<ArrowRight size={15} /></button></div>} />
      <div className="inbox-layout"><section className="conversation-queue" aria-label="会话队列"><div className="queue-heading"><h2>待处理 <span>{conversations.length}</span></h2><Inbox size={17} /></div><div className="queue-filter"><Search size={15} /><span>演示会话</span><SlidersHorizontal size={15} /></div>{conversations.map(item => <button key={item.id} className={`queue-item ${item.id === conversationId ? 'selected' : ''}`} onClick={() => { setConversationId(item.id); updateQuery('conversation', item.id, true); }}><div><span className="person-avatar">{item.initials}</span><strong>{item.name}</strong><time>{item.messages.at(-1)?.time}</time></div><h3>{item.subject}</h3><p>{item.messages.at(-1)?.text}</p><div><Status tone={item.ownership === 'pending' ? 'attention' : 'neutral'}>{ownershipNames[item.ownership]}</Status><small>{item.lifecycle && lifecycleNames[item.lifecycle.phase]} · {item.id}</small></div></button>)}</section>
        <section className="conversation-main" aria-label="当前会话"><div className="conversation-heading"><div><h2>{conversation.name}</h2><span>{conversation.subject}</span></div><button className="icon-button" aria-label="会话信息" onClick={() => setToast('会话中的顾客和消息均为虚构样本，当前没有真实发送权限。')}><MoreHorizontal size={20} /></button></div><div className={`ownership-strip ownership-${conversation.ownership}`}><span className="ownership-dot" /><strong>{ownershipNames[conversation.ownership]}</strong><span>{conversation.ownership === 'assistant' ? '尚未发送回复' : conversation.ownership === 'pending' ? '自动起草已停止' : '当前坐席负责回复'}</span></div>
          <LifecyclePanel key={conversation.id} conversation={conversation} onUpdate={next => mutateConversation(() => next)} onSampleMessage={() => appendSampleMessage(conversation.id, 'I have another question about the green option.')} onUnderstanding={() => go('/support/semantics')} /><div className="message-thread">{conversation.messages.map(message => <div className={`chat-message chat-${message.from}`} key={message.id}><div><strong>{message.from === 'customer' ? conversation.name : '当前坐席'}</strong><time>{message.time}</time></div><p>{message.text}</p></div>)}{conversation.reason && <div className="thread-event"><Users size={15} /><span>{conversation.reason}</span></div>}{conversation.archivedDraft && <details className="historical-draft"><summary>查看历史草稿</summary><p>{conversation.archivedDraft}</p><small>历史上下文，不可直接发送</small></details>}</div>
          <div className="reply-area"><div className="reply-title"><strong>{conversation.ownership === 'human' ? '人工回复草稿' : '答复草稿'}</strong><span>未发送</span></div><label className="sr-only" htmlFor="reply-draft">编辑回复草稿</label><textarea id="reply-draft" placeholder={conversation.ownership === 'pending' ? '等待人工接管，自动起草已停止' : '先核对商品事实，再起草回复'} value={conversation.draft} disabled={conversation.ownership === 'pending' || !lifecycleCanRespond(conversation)} onChange={event => mutateConversation(item => ({ ...item, draft: event.target.value }))} />
            <div className="reply-tools">{conversation.ownership === 'assistant' ? <button className="button secondary" disabled={!lifecycleCanRespond(conversation)} onClick={() => { const result = createReplyDraft(conversation, conversationProduct.english, conversationProduct.stock); if (result.error) setToast(result.error); else { mutateConversation(() => result.conversation); setToast('已根据演示商品事实起草，尚未发送。'); } }}><Pencil size={15} />起草回复</button> : conversation.ownership === 'pending' ? <button className="button primary" onClick={() => { const item = supportState.handoff.cases.find(row => row.conversationId === conversation.id && row.phase !== 'closed'); item ? openHandoffCase(item.id) : setToast('先在转接决策中核对接续记录。'); }}><Users size={15} />查看接续并确认</button> : <span className="muted">自动起草保持停止</span>}<button className="text-button" disabled={conversation.ownership !== 'assistant' || !lifecycleCanRespond(conversation)} onClick={() => setHandoffOpen(true)}>转交人工</button><button className="button primary send-button" disabled={!conversation.draft.trim() || !lifecycleCanRespond(conversation)} onClick={() => setSendPreview(true)}><Send size={15} />查看发送预览</button></div>{conversation.note && <p className="composer-note">{conversation.note}</p>}</div>
        </section>
        <aside className="customer-context" aria-label="顾客与商品上下文"><h2>当前上下文</h2><div className="customer-profile"><span className="person-avatar large">{conversation.initials}</span><strong>{conversation.name}</strong><span>英文顾客 / 演示样本</span></div><div className="context-section"><div className="section-heading"><h3>关联商品</h3><Package size={16} /></div><ProductMark product={conversationProduct} /><h4>{conversationProduct.name}</h4><p>{conversationProduct.sku}</p><dl><div><dt>库存</dt><dd>{conversationProduct.stock === null ? '待核验' : `${conversationProduct.stock}件`}</dd></div><div><dt>售价</dt><dd>{money(conversationProduct.price)}</dd></div><div><dt>订单身份</dt><dd>尚未核验</dd></div></dl></div><div className="evidence-note"><ShieldCheck size={16} /><span>具体规格与订单归属需先核验。没有历史订单时，不生成虚构履约结论。</span></div><div className="context-section"><h3>建议下一步</h3><p>确认顾客需要的规格；如涉及订单或退款，先核验身份与业务规则。</p></div></aside>
      </div>
    </>;
  }

  function FeatureBrief({ item }: { item: Screen }) {
    return <><PageHeader title={item.title} eyebrow={`${sectionLabel} / ${item.title}`} description={item.pattern} action={<button className="button secondary" onClick={() => setBrief(item)}>查看交互方案<FileText size={15} /></button>} /><div className="design-pending"><span className="design-draft-mark"><Pencil size={24} /></span><div><Status>设计细化中</Status><h2>这项能力已保留在整体设计范围</h2><p>这里先呈现输入、过程和结果的设计约束。此预览尚未实现这项业务，不会返回虚构执行结果。</p></div></div><section className="feature-flow"><h2>主要操作路径</h2><ol>{item.flow.map(step => <li key={step}>{step}</li>)}</ol><h2>需要在当前页看清的信息</h2><div className="field-summary">{item.critical_fields.map(field => <span key={field}>{field}</span>)}</div><div className="inline-notice"><AlertCircle size={17} /><p>无数据、未连接、权限不足和运行失败将分别说明原因；外部执行前仍需核验授权与修改内容。</p></div></section></>;
  }

  const tasks = previewTasks(products, [], conversations);

  function Tasks() {
    return <><PageHeader title="任务中心" description="先定位具体商品、计划或会话，再继续核对。" /><section className="task-list" aria-label="本地样例任务">{tasks.map(task => <button key={task.id} onClick={() => openTarget(task.target)}><span className="task-type"><ClipboardList size={18} />{task.title}</span><strong>{task.object}</strong><Status tone="attention">{task.status}</Status><ChevronRight size={17} /></button>)}</section><div className="evidence-note"><ShieldCheck size={17} /><span>本页为可定位的本地样例待办，状态跟随当前对象；没有云端调度，也不代表项目工作项完成。利润待办先打开商品，不覆盖已有测算输入。</span></div></>;
  }

  const searchEntries = navigationIndex([
    ...pages.filter(item=>mayVisit(item.route)&&(item.module!=='support'||careGroups[item.route])).map(item => ({ title: item.route === '/ads/strategies' ? '营销策略生成' : item.route === '/ads/scenarios' ? '场景化定向' : item.route === '/ads/lookalike' ? 'Lookalike 扩展' : item.route === '/ads/audiences' ? '核心受众定向' : item.route === '/ads/profiles' ? '用户画像建模' : item.title, detail: item.primary_role, route: item.route })),
    ...primaryNav.filter(item=>mayVisit(item.route)).map(item => ({ title: item.title, detail: '工作区', route: item.route })),
    { title: '商品与选品', detail: '商品中心', route: '/insights/opportunities?catalog=1' },
    ...Object.entries(marketGroups).flatMap(([route,g])=>Object.entries(g.tabs).map(([tab,title])=>({title,detail:g.title,route:route+'?tab='+tab}))),
  ], account?[]:products, [], [], account?[]:tasks);
  const resultSearch = searchNavigation(searchEntries, searchText);

  return <>
    <WorkbenchShell path={path} params={params} screens={pages} activeNav={activeNav}
      count={tasks.length} go={go} onSearch={() => setSearchOpen(true)}>
      <main id="main-content" tabIndex={-1} className={`workspace-content ${path === '/support/inbox' && (params.has('legacy')||params.has('run')) ? 'service-content' : ''}`}>
        {path === '/' ? account?<AccountHome user={account}/>:Dashboard()
        : path === integrationPage.route ? <Suspense fallback={<p role="status">正在打开多维数据整合…</p>}><DataIntegration
          requested={params.get('result')} requestedSpace={params.get('workspace')}
          onReport={(workspace,id) => {
            const route = id ? integrationPage.route + '?' + new URLSearchParams({ workspace, result:id }) : integrationPage.route;
            history.replaceState(null, '', '#' + route);
            setAddress(route);
          }}/></Suspense>
        : careGroups[path] && !params.has('legacy') && !params.has('run') && !params.has('job')
          ? <Suspense fallback={<p role="status">正在打开智能客服…</p>}><CareDesk path={path} params={params}/></Suspense>
        : marketGroups[path] && !['legacy','catalog','product','fromProduct','job','dataset'].some(key=>params.has(key))
          ? <Suspense fallback={<p role="status">正在打开市场洞察…</p>}><MarketWorkspace path={path} params={params}/></Suspense>
        : path === '/insights/opportunities' ? params.get('run')==='difference'?<Suspense fallback={<p role="status">正在打开差异化产品方向…</p>}><LocalDifferentiationRuntime /></Suspense>:params.get('run')==='score'?<Suspense fallback={<p role="status">正在打开新品潜力评分…</p>}><LocalProductPotentialRuntime /></Suspense>:params.get('run')==='supply'?<Suspense fallback={<p role="status">正在打开供需分析…</p>}><LocalSupplyDemandRuntime /></Suspense>:Opportunities()
        : path === '/insights/profit' ? (params.get('run')==='risk'?<Suspense fallback={<p role="status">正在打开风险资讯监控…</p>}><LocalSupplyRiskRuntime /></Suspense>:Profit())
        : path === '/insights/reports' ? <Suspense fallback={<p role="status">正在打开看板、报告与预警…</p>}><>{params.get('run')==='local'?(params.get('panel')==='reports'?<LocalReportRuntime />:params.get('panel')==='alerts'?<LocalAlertsRuntime />:params.get('panel')==='notifications'?<LocalNotificationsRuntime />:<LocalDashboardRuntime />):<ReportWorkspace state={reportState} setState={setReportState} onConnections={() => go('/data/connections')} />}</></Suspense>
        : path === '/insights/competitors' ? params.get('run')==='marketing'?<Suspense fallback={<p role="status">正在打开营销打法简报…</p>}><LocalMarketingRuntime /></Suspense>:params.get('run')==='reviews'?<Suspense fallback={<p role="status">正在打开竞品评论分析…</p>}><LocalReviewAnalysisRuntime /></Suspense>:<Suspense fallback={<p role="status">正在打开竞品监控…</p>}><>{params.get('run')==='local'?<LocalCompetitorRuntime />:<CompetitorWorkspace state={competitorState} setState={setCompetitorState} onConnections={() => go('/data/connections')} />}</></Suspense>
        : path === '/insights/forecast' ? <Suspense fallback={<p role="status">正在打开趋势与事件…</p>}><>{params.get('run') === 'concepts' ? <LocalConceptRuntime /> : params.get('run') === 'local' ? <LocalForecastRuntime calendarPanel={params.get('panel') === 'calendar'} onPanelChange={calendar => updateQuery('panel', calendar ? 'calendar' : '')} /> : <ForecastWorkspace state={forecastState} setState={setForecastState} onConnections={() => go('/data/connections')} />}</></Suspense>
        : path === '/insights/budget' ? <Suspense fallback={<p role="status">正在打开预算与出价…</p>}><>{params.get('run') === 'local' ? <LocalBudgetRuntime /> : <BudgetWorkspace state={budgetState} setState={setBudgetState} onConnections={() => go('/data/connections')} />}</></Suspense>
        : path === '/ads/attribution' && params.get('run')==='local' && (params.has('job') || params.get('from')==='harvest') ?
          <Suspense fallback={<p role="status">正在打开归因分析…</p>}><LocalAttributionRuntime /></Suspense>
        : path === '/ads/attribution' ? <Suspense fallback={<p role="status">正在打开效果监测优化…</p>}><AttributionWorkspace /></Suspense>
        : path === '/ads/scenarios' && !params.get('panel') && !params.has('job') && !params.has('evaluation') && params.get('run') !== 'preview' ?
          <Suspense fallback={<p role="status">正在打开场景化定向…</p>}><SceneTargeting key={params.toString()} params={params}/></Suspense>
        : path === '/ads/scenarios' ? <Suspense fallback={<p role="status">正在打开场景广告…</p>}><>{params.get('run') === 'local' ? <LocalScenarioRuntime /> : <ScenarioWorkspace state={scenarioState} setState={setScenarioState} audience={audienceState} profilesCurrent={audienceSourceCurrent} onAudience={() => go('/ads/audiences')} onConnections={() => go('/data/connections')} onCopywriting={() => go('/ads/copywriting')} />}</></Suspense>
        : path === '/ads/lookalike' && !params.get('panel') && !params.has('job') && params.get('run') !== 'preview' ?
          <Suspense fallback={<p role="status">正在打开相似人群扩展…</p>}><GrowthWorkspace key={params.toString()} params={params}/></Suspense>
        : path === '/ads/lookalike' ? <Suspense fallback={<p role="status">正在打开种子与相似扩展…</p>}><>{params.get('run') === 'expand' ? <LocalLookalikeRuntime /> : params.get('run') === 'local' ? <LocalSeedRuntime /> : <LookalikeWorkspace state={lookalikeState} setState={setLookalikeState} audience={audienceState} audienceCurrent={audienceSourceCurrent} onAudience={() => go('/ads/audiences')} notify={setToast} />}</></Suspense>
        : path === '/ads/profiles' && !params.get('panel') && !params.has('dataset') && params.get('run') !== 'preview' ?
          <Suspense fallback={<p role="status">正在打开用户画像建模…</p>}><MemberWorkspace params={params}/></Suspense>
        : path === '/ads/profiles' ? <Suspense fallback={<p role="status">正在打开标签与画像…</p>}><>{params.get('run') === 'local' ? params.get('panel') === 'knowledge' ? <LocalTagKnowledgeRuntime /> : params.get('panel') === 'profiles' ? <LocalProfileRuntime /> : <LocalTagRuntime /> : <ProfileWorkspace state={consumerWorkspace} setState={setConsumerWorkspace} onOpenAudience={() => go('/ads/audiences')} />}</></Suspense>
        : path === '/ads/audiences' && !params.get('panel') && !params.has('dataset') && params.get('run') !== 'preview' ?
          <Suspense fallback={<p role="status">正在打开核心受众定向…</p>}><TargetingWorkspace params={params}/></Suspense>
        : path === '/ads/audiences' ? <Suspense fallback={<p role="status">正在打开受众圈选…</p>}><>{params.get('run') === 'local' ? params.get('panel') === 'packages' ? <LocalPackageRuntime /> : <LocalAudienceRuntime /> : <AudienceBuilder state={audienceState} setState={setAudienceState} notify={setToast} sourceIsCurrent={audienceSourceCurrent} onOpenProfiles={() => go('/ads/profiles')} />}</></Suspense>
        : path === '/ads/copywriting' ? <Suspense fallback={<p role="status">正在打开 AI 文案生成…</p>}>
          {params.get('run') === 'copy' && (params.has('copy_id') || params.has('selling_points') || params.has('job')) ? <LocalCopyRuntime />
            : params.get('run') === 'local' && params.has('job') ? <LocalSellingPointRuntime />
            : <GuidedCopy key={params.get('workspace') || ''} params={params}/>}
          </Suspense>
        : path === '/ads/creative' ? <Suspense fallback={<p role="status">正在打开 AI 图文创意生成…</p>}>
          {params.get('run') === 'compose' && params.has('job') ? <LocalComposeRuntime />
            : params.get('run') === 'templates' && params.has('template') ? <LocalTemplateRuntime />
            : params.get('run') === 'local' && params.has('result') ? <LocalImageRuntime />
            : <GuidedCreative key={params.toString()} params={params}/>}
        </Suspense>
        : path === '/ads/strategies' && !(params.has('job') && ['launch','harvest','repurchase','winback'].includes(params.get('run')||'')) ?
          <Suspense fallback={<p role="status">正在打开营销策略生成…</p>}><GuidedStrategies key={params.toString()} params={params} product={selectedProduct?.name}/></Suspense>
        : path === '/ads/strategies' ? params.get('run')==='winback'?<Suspense fallback={<p role="status">正在打开流失召回策略…</p>}><LocalWinbackRuntime /></Suspense>:params.get('run')==='repurchase'?<Suspense fallback={<p role="status">正在打开会员复购策略…</p>}><LocalRepurchaseRuntime /></Suspense>:params.get('run')==='harvest'?<Suspense fallback={<p role="status">正在打开效果诊断…</p>}><LocalHarvestRuntime /></Suspense>:params.get('run')==='launch'?<Suspense fallback={<p role="status">正在打开新品引爆策略…</p>}><LocalLaunchRuntime /></Suspense>:null : path === '/support/sentiment' && params.get('run') === 'local' ? <Suspense fallback={<p role="status">正在打开情绪检测与轨迹…</p>}><LocalEmotionRuntime /></Suspense> : path === '/support/semantics' && params.get('run') === 'meaning' ? <Suspense fallback={<p role="status">正在打开上下文语义解析…</p>}><LocalMeaningRuntime /></Suspense> : path === '/support/semantics' && params.get('run') === 'intents' ? <Suspense fallback={<p role="status">正在打开NLP意图分类…</p>}><LocalIntentClassificationRuntime /></Suspense> : path === '/support/semantics' && params.get('run') === 'extract' ? <Suspense fallback={<p role="status">正在打开神经实体提取…</p>}><LocalEntityExtractionRuntime /></Suspense> : path === '/support/semantics' && params.get('run') === 'entities' ? <Suspense fallback={<p role="status">正在打开实体参考词表…</p>}><LocalEntityCatalogRuntime /></Suspense> : (path === '/support/semantics' || path === '/support/sentiment') ? <Suspense fallback={<p role="status">正在打开原话核对…</p>}><><UnderstandingWorkspaces mode={path === '/support/semantics' ? 'semantics' : 'sentiment'} state={supportState} setState={setSupportState} conversation={conversation} product={conversationProduct} catalog={products} replySettings={replyWorkspaceState.drafts[conversation.id]?.settings || defaultReplySettings} hasReplyText={!!replyWorkspaceState.drafts[conversation.id]?.text} onSelectConversation={setConversationId} onBack={() => go('/support/inbox')} onOpenOther={() => go(path === '/support/semantics' ? '/support/sentiment' : '/support/semantics')} onUseReply={useUnderstandingInReply} onOpenHandoff={openUnderstandingHandoff} onSampleMessage={(text, unknownTime) => { const message = { id: crypto.randomUUID(), from: 'customer' as const, text, time: '样例', occurredAt: unknownTime ? null : new Date().toISOString() }; mutateConversation(item => appendMessage(item, message)); }} /></></Suspense> : path === '/support/analytics' && params.get('run')==='local' ? <Suspense fallback={<p role="status">正在打开对话数据统计…</p>}><LocalServiceMetricsRuntime /></Suspense>
        : path === '/support/analytics' ? <><Suspense fallback={<p role="status">正在打开客服统计…</p>}><ServiceAnalyticsWorkspace state={supportState} setState={setSupportState} onOpenConversation={id => openTarget({ kind: 'conversation', id })} onConnections={() => go('/data/connections')} onSampleMessage={() => appendSampleMessage('CS-1048', 'Please check the latest details before using the previous service result.')} /></Suspense></>
        : path === '/support/recommendations' ? <Suspense fallback={<p role="status">正在打开商品推荐…</p>}><>{params.get('run')==='updates'?<LocalRecommendationUpdateRuntime />:params.get('run')==='content'?<LocalContentRecommendationRuntime />:<RecommendationWorkspace state={supportState} setState={setSupportState} conversation={conversation} catalog={products} reviewVersions={replyReviewVersions} onSelectConversation={setConversationId} onBack={() => go('/support/inbox')} onUnderstanding={() => go('/support/semantics')} onSampleMessage={() => appendSampleMessage(conversation.id, 'Please check another option before recommending anything.')} />}</></Suspense> : path === '/support/handoff' && params.get('run')==='timing' ? <Suspense fallback={<p role="status">正在打开转接时机…</p>}><LocalHandoffTimingRuntime /></Suspense> : path === '/support/handoff' && params.get('run')==='purchase' ? <Suspense fallback={<p role="status">正在打开高意向识别…</p>}><LocalPurchaseIntentRuntime /></Suspense> : path === '/support/handoff' && params.get('run')==='complex' ? <Suspense fallback={<p role="status">正在打开复杂问题识别…</p>}><LocalComplexIssueRuntime /></Suspense>
        : path === '/support/handoff' ? <><HandoffDecisionWorkspace state={supportState} setState={setSupportState} conversation={conversation} product={conversationProduct} onSelectConversation={setConversationId} onBack={() => go('/support/inbox')} onOpenCase={openHandoffCase} notify={setToast} onOpenUnderstanding={() => go('/support/sentiment')} onSampleMessage={text => appendSampleMessage(conversation.id, text)} /></> : path === '/support/collaboration' && params.get('run')==='metrics' ? <Suspense fallback={<p role="status">正在打开人机协同统计…</p>}><LocalCollaborationMetricsRuntime /></Suspense> : path === '/support/collaboration' && params.get('run')==='handoff' ? <Suspense fallback={<p role="status">正在打开人工接续…</p>}><LocalHandoffRuntime /></Suspense>
        : path === '/support/collaboration' ? <><CollaborationWorkspace state={supportState} setState={setSupportState} conversation={collaborationConversation} product={collaborationProduct} onSelectConversation={setConversationId} onBack={() => { setConversationId(collaborationConversation.id); go('/support/inbox'); }} onOpenCase={openHandoffCase} notify={setToast} onOpenUnderstanding={() => go('/support/sentiment')} onSampleMessage={text => appendSampleMessage(collaborationConversation.id, text)} /></>
        : path === '/support/replies' ? <>{params.get('run')==='deliver'?<Suspense fallback={<p role="status">正在打开多模态回复…</p>}><LocalReplyDeliveryRuntime /></Suspense>:params.get('run')==='generate'?<Suspense fallback={<p role="status">正在打开个性化回复生成…</p>}><LocalReplyGenerationRuntime /></Suspense>:params.get('run')==='evaluate'?<Suspense fallback={<p role="status">正在打开回复效果评估…</p>}><LocalReplyEvaluationRuntime /></Suspense>:<Suspense fallback={<p role="status">正在打开回复准备…</p>}><ReplyWorkbench reviewVersions={replyReviewVersions} state={replyWorkspaceState} setState={setReplyWorkspaceState} conversation={conversation} product={conversationProduct} conversations={conversations} onSelectConversation={setConversationId} onBack={() => go('/support/inbox')} notify={setToast} onSampleMessage={() => { const message = { id: crypto.randomUUID(), from: 'customer' as const, text: 'I would prefer a short text reply. Please confirm the exact color before making a promise.', time: '样例', occurredAt: new Date().toISOString() }; mutateConversation(item => appendMessage(item, message)); setToast('已载入虚构新消息，旧回复版本保留；待用草稿需重新核对。'); }} onUseReply={version => { const result = applyReplyToConversation(conversation, conversationProduct, version, replyWorkspaceState.knowledge, replyReviewVersions); if (result.error) setToast(result.error); else { mutateConversation(() => result.conversation); setToast('已送回会话草稿，没有发送消息。'); go('/support/inbox'); } }} /></Suspense>}</>
        : path === '/support/interaction' ? <>{params.get('run')==='local'?<Suspense fallback={<p role="status">正在打开上下文快捷回复…</p>}><LocalQuickReplyRuntime /></Suspense>:<Suspense fallback={<p role="status">正在打开会话工具…</p>}><InteractionWorkspace state={supportState} setState={setSupportState} conversation={conversation} product={conversationProduct} onSelectConversation={setConversationId} onOpenConversation={id => openTarget({ kind: 'conversation', id })} onOpenHandoff={() => go('/support/handoff')} onOpenCase={openHandoffCase} onSampleMessage={unknownTime => { const message = { id: crypto.randomUUID(), from: 'customer' as const, text: 'Please check the green option. Literal sample [A+B] — 你好 🌏.', time: '样例', occurredAt: unknownTime ? null : new Date().toISOString() }; mutateConversation(item => appendMessage(item, message)); }} /></Suspense>}</>
        : path === '/support/inbox' ? <>{params.get('run') === 'local' ? <Suspense fallback={<p role="status">正在打开客服会话…</p>}><LocalSupportRuntime /></Suspense> : missingConversation ? <div className="empty-state"><h1>找不到指定会话</h1><p>该编号不在当前本地样例中，没有打开其他消费者资料。</p><button className="button secondary" onClick={() => updateQuery('conversation', '')}>返回会话队列</button></div> : Support()}</>
        : path === '/data/connections' ? <DataSourcesWorkspace state={dataPreparationState} setState={setDataPreparationState} notify={setToast} />
        : path === '/tasks' ? Tasks() : screen ? FeatureBrief({ item: screen }) : <div className="empty-state"><h1>暂未找到这个工作区</h1><button className="button secondary" onClick={() => go('/')}>回到工作台</button></div>}
      </main>
    </WorkbenchShell>
    <div className="toast-region" role="status" aria-live="polite">{toast && <div className="toast"><CheckCheck size={18} /><span>{toast}</span><button className="icon-button" aria-label="关闭提示" onClick={() => setToast('')}><X size={15} /></button></div>}</div>
    {searchOpen && <Modal title="搜索工作区" onClose={() => setSearchOpen(false)}><label className="command-input"><Search size={19} /><input autoFocus aria-label="搜索工作区内容" placeholder="商品、会话编号、计划、任务或功能" value={searchText} onChange={event => setSearchText(event.target.value)} /></label><p className="command-count" role="status">{searchText.trim() ? `找到${resultSearch.total}项${resultSearch.total > resultSearch.items.length ? `，显示前${resultSearch.items.length}项；请补充关键词缩小范围` : ''}` : '输入名称、编号或关键词；仅检索当前本地样例。'}</p><div className="command-results">{resultSearch.items.length ? resultSearch.items.map(item => <button key={item.key} data-search-key={item.key} onClick={() => { openTarget(item.target); setSearchOpen(false); setSearchText(''); }}><span><strong>{item.title}</strong><small>{item.type} / {item.detail}</small></span><ArrowRight size={16} /></button>) : <div className="empty-state compact-empty"><h3>{searchText.trim() ? '没有匹配的内容' : '从要处理的对象开始'}</h3><p>可搜索CS-1042、预算审核、商品名称或工作区功能。</p></div>}</div><footer className="modal-footer"><span>使用Tab选择结果，Esc关闭</span></footer></Modal>}
    {comparing && <Modal title="比较已选商品" wide onClose={() => setComparing(false)}><div className="comparison-grid" style={{ gridTemplateColumns: `repeat(${compare.length}, minmax(0, 1fr))` }}>{compare.map(id => { const product = products.find(item => item.id === id)!; return <section key={id}><ProductMark product={product} large /><h3>{product.name}</h3><dl><div><dt>售价</dt><dd>{money(product.price)}</dd></div><div><dt>近7天样本销量</dt><dd>{product.orders}</dd></div><div><dt>增长</dt><dd>{product.growth}%</dd></div><div><dt>竞争</dt><dd>{product.competition}</dd></div></dl><p>{product.description}</p><button className="button secondary full-width" onClick={() => { setComparing(false); setProfitProduct(product); }}>测算这款商品</button></section>; })}</div><footer className="modal-footer"><span>相同市场、观察窗口与币种 / 全部为演示样本</span></footer></Modal>}
    {handoffOpen && <Modal title="转交人工，保留当前上下文" onClose={() => setHandoffOpen(false)}><div className="modal-body"><p>会话 <strong>{conversation.id}</strong> / {conversation.name}</p><label className="form-field">转接原因<select value={handoffReason} onChange={event => setHandoffReason(event.target.value)}><option>顾客要求人工核验</option><option>涉及退款或售后规则</option><option>商品或订单资料不足</option></select></label><div className="handoff-summary"><h3>接续时将保留</h3><p><Check size={16} />{conversation.messages.length}条消息与关联商品</p><p><Check size={16} />当前草稿和转接原因</p><p><Check size={16} />当前问题与已知缺口</p></div><p className="muted">请求后自动起草停止。此处只演示本地状态，不调用Zendesk分派。</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setHandoffOpen(false)}>取消</button><button className="button primary" onClick={() => { const result = beginHandoff(supportState, conversation.id, conversationProduct, { reason: handoffReason, priority: 'normal', expectedContextKey: handoffContextKey(conversation, conversationProduct), id: crypto.randomUUID(), at: new Date().toISOString() }); if (result.error) { setToast(result.error); return; } setSupportState(result.state); setHandoffOpen(false); setToast('本地接续包已保存，自动起草已停止，尚未投递或接管。'); }}>确认请求人工</button></footer></Modal>}
    {sendPreview && <Modal title="检查发送内容" onClose={() => setSendPreview(false)}><div className="modal-body"><p>收件人 <strong>{conversation.name}</strong> / 会话{conversation.id}</p><div className="message-preview">{conversation.draft}</div><div className="inline-notice"><AlertCircle size={17} /><p>真实消息授权尚未完成，当前预览不会发送顾客消息。</p></div></div><footer className="modal-footer"><button className="button primary" onClick={() => setSendPreview(false)}>返回继续编辑</button></footer></Modal>}
    {brief && <Modal title={`${brief.title}交互方案`} wide onClose={() => setBrief(null)}><div className="modal-body"><p>{brief.primary_role} / {brief.pattern}</p><ol className="brief-steps">{brief.flow.map(step => <li key={step}>{step}</li>)}</ol><h3>需求与结果</h3>{brief.requirements.map(req => <div className="brief-requirement" key={req.id}><strong>{req.name}</strong><p>{req.acceptance}</p></div>)}<p className="muted">设计草案，业务与接口尚未实现，不记为验收通过。</p></div><footer className="modal-footer"><button className="button primary" onClick={() => setBrief(null)}>返回工作区</button></footer></Modal>}
  </>;
}

function MiniTrend({ rising }: { rising: boolean }) {
  return <svg className={`mini-trend ${rising ? 'rising' : ''}`} viewBox="0 0 70 20" aria-hidden="true"><path d={rising ? 'M1 18 12 14 22 16 31 9 40 11 50 7 59 8 69 2' : 'M1 4 12 9 22 6 31 11 40 9 50 15 59 12 69 17'} /></svg>;
}

export default App;
