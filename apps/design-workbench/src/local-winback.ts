// Original five fixed inputs;independent scope and draft key.
export {restoreLaunch as restoreWinback,launchPayload as winbackPayload} from './local-launch';
export type {LaunchDraft as WinbackDraft} from './local-launch';
export const winbackJobNames:Record<string,string>={queued:'等待处理',running:'正在生成固定截点召回建议',succeeded:'召回方案已保存',failed:'生成未完成',cancelled:'已停止'};
export const winbackCategories={cohort:'候选名单与分层',followup:'分层跟进',premises:'渠道与效果前提'};
