import {fixedVersionKey,type Version,type DataRecord} from './local-api.ts';
import type {ProfileInput} from './local-profiles.ts';
export type TagCatalogue={key:string;label:string;field_id:string;counts:{matched:number;unmatched:number;unknown:number};conditions:unknown};
export type TagKnowledge={knowledge:{version:Version;knowledge_id:string;name:string;description:string;snapshot_version:Version;tag_rule_version:Version;catalogue:TagCatalogue[];consumer_count:number;identity_fields:string[];created_at:string;provenance:{gaps:string[]}};head:{id:string;current_version:Version;archived:boolean;version:Version}};
export type TagRetrieval={knowledge_version:Version;catalogue:TagCatalogue[];identity_fields:string[];items:{record:DataRecord;tags:{key:string;label:string;cell:{state:string;value:unknown}}[]}[];page:{next_cursor:string|null;has_more:boolean}};
export function currentTagKnowledge(value:TagKnowledge):TagKnowledge{
 if(value.head.archived||fixedVersionKey(value.head.current_version)!==fixedVersionKey(value.knowledge.version))throw new Error('该知识库已归档或已有新版本，请选择当前版本。');return value;
}
export function bindProfileKnowledge(input:ProfileInput,selectedId:string,value:TagKnowledge|null):ProfileInput{
 if(!selectedId)return input;
 if(!value||value.knowledge.version.id!==selectedId)throw new Error('先读取并核对所选标签知识版本。');
 currentTagKnowledge(value);
 if(input.tag_versions.length!==1||fixedVersionKey(input.tag_versions[0])!==fixedVersionKey(value.knowledge.snapshot_version))throw new Error('标签来源与知识库导入版本不同，请重新读取知识库。');
 return {...input,tag_knowledge_version:value.knowledge.version};
}
