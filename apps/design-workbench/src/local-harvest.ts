// Fixed source selection follows the shared strategy request contract.
export {restoreLaunch as restoreHarvest,launchPayload as harvestPayload} from './local-launch';
export type {LaunchDraft as HarvestDraft} from './local-launch';
export const harvestJobNames:Record<string,string>={queued:'等待处理',running:'正在生成固定效果诊断',succeeded:'效果诊断方案已保存',failed:'生成未完成',cancelled:'已停止'};
export const harvestCategories={audience:'待转化人群建议',bid:'出价优化建议',budget:'预算优化建议',creative:'创意优化建议'};
