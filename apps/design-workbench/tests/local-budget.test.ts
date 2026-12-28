import test from 'node:test';
import assert from 'node:assert/strict';
import {budgetUnits,freshBudget,restoreBudget,fromBudgetSource,budgetDefinitions,budgetRulesChanged,budgetRuleCurrent,budgetJobName,type BudgetSource,type BudgetRule,type BudgetConstraints,type BudgetPolicy} from '../src/local-budget.ts';
const ref={id:'11111111-1111-4111-8111-111111111111',revision:1,sha256:'a'.repeat(64)};

test('budget money uses exact minor units including large numbers and currency precision',()=>{
 assert.equal(budgetUnits('999999999999999999999.99',2),99999999999999999999999n);assert.equal(budgetUnits('0.007',3),7n);assert.equal(budgetUnits('100',0),100n);assert.equal(budgetUnits('1.001',2),null);assert.equal(budgetUnits('-1',2),null);assert.equal(budgetUnits('NaN',2),null);assert.equal(budgetUnits('01.00',2),null);assert.equal(budgetUnits('1.000',2),100n);
});
test('draft recovery is scoped and never restores a checked confirmation or another space',()=>{
 const d=freshBudget('one');d.sourceId=ref.id;d.form.total='still unfinished';const r=restoreBudget(JSON.stringify({...d,confirmed:true}),'one');assert.equal(r.form.total,'still unfinished');assert.equal('confirmed' in r,false);assert.equal(restoreBudget(JSON.stringify(d),'two').sourceId,'');assert.equal(restoreBudget('{bad','one').sourceId,'');
});
test('campaign-only data cannot be silently converted to ad group identities',()=>{
 const source={snapshot:{fields:[{id:'platform'},{id:'account_id'},{id:'campaign_id'}]},records:[]} as BudgetSource;assert.throws(()=>fromBudgetSource(source,freshBudget('one').form),/campaign/);
});
test('explicit source preparation keeps existing limits and leaves new groups unselected',()=>{
 const fields=['platform','account_id','ad_group_id','date','currency','report_timezone','report_date_basis','attribution_model','conversion_action'];const row=(id:string)=>({record_id:id,cells:Object.entries({platform:'google_ads',account_id:'SIM',ad_group_id:id,date:'2026-10-20',currency:'CNY',report_timezone:'Asia/Shanghai',report_date_basis:'interaction_date',attribution_model:'SIM',conversion_action:'SIM-purchase'}).map(([field_id,value])=>({field_id,cell:{state:'known',type:'text',value}}))});const source={snapshot:{fields:fields.map(id=>({id}))},records:[row('A'),row('B')]} as BudgetSource;const first=fromBudgetSource(source,freshBudget('one').form);assert.equal(first.currency,'CNY');assert.equal(first.groups[0].minimum,'');assert.equal(first.groups[0].selected,true);first.groups[0].minimum='10.00';const next=fromBudgetSource({...source,records:[...source.records,row('C')]},first);assert.equal(next.groups[0].minimum,'10.00');assert.equal(next.groups[2].selected,false);
});
test('rule comparisons ignore key order and a total-budget change does not change rule definitions',()=>{
 const form=freshBudget('one').form;const defs=budgetDefinitions(form);const rule=<T,>(definition:T):BudgetRule<T>=>({definition:{name:'fixed',definition,version:ref},head:{policy_id:ref.id,latest_definition_version:ref}});const c=rule(defs.constraints) as BudgetRule<BudgetConstraints>,p=rule(defs.policy) as BudgetRule<BudgetPolicy>;assert.equal(budgetRulesChanged({...form,total:'999.00'},c,p),false);assert.equal(budgetRulesChanged({...form,objective:'clicks'},c,p),true);assert.equal(budgetRuleCurrent(c),true);assert.equal(budgetRuleCurrent({...c,head:{...c.head,latest_definition_version:{...ref,revision:2}}}),false);assert.equal(budgetJobName('unknown'),'状态待核对');
});
