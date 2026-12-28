// Same original five fixed inputs; this flow keeps its own scope and draft key.
export {restoreLaunch as restoreRepurchase,launchPayload as repurchasePayload} from './local-launch';
export type {LaunchDraft as RepurchaseDraft} from './local-launch';
export const repurchaseJobNames:Record<string,string>={queued:'等待处理',running:'正在生成固定订单复购建议',succeeded:'复购方案已保存',failed:'生成未完成',cancelled:'已停止'};
export const repurchaseCategories={timing:'复购时机',crosssell:'交叉销售',coupon:'优惠券建议'};
