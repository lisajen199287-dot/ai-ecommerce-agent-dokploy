"""Explicit local lifecycle and reviewed-intent projection, never a classifier."""
from copy import deepcopy
from .store import Failure

ALLOWED={'start':(['new'],'active'),'update_topic':(['active','closing'],'active'),
    'resolve':(['active'],'closing'),'close':(['closing'],'closed'),'reopen':(['closed'],'active')}
MAX_EVENTS_PER_CONVERSATION=1200
MAX_EVENTS_PER_WORKSPACE=3000
MAX_COMMANDS_PER_WORKSPACE=4000
HANDOFF_OWNERSHIP={'handoff_requested':(['assistant'],'transfer_requested'),'handoff_accepted':(['transfer_requested'],'human'),
    'handoff_failed':(['transfer_requested'],'transfer_failed'),'handoff_retry':(['transfer_failed'],'transfer_requested'),'handoff_refresh':(['transfer_requested','transfer_failed'],None)}


def initial(topic):
    return dict(lifecycle='new',topic=topic or '主题待核验',intent_state=None,ownership='assistant',
        manual_assistant_frozen=False,tracking='owned_local_state_only',intent_review_event_id=None)


def legacy(ctx):
    """The V20 display default is retained, without inventing a historical event."""
    topic=ctx['observations']['topic'];value=initial(topic['value'] if topic else None)
    value.update(lifecycle='active' if ctx['message_count'] else 'new',tracking='legacy_V20_display_default_no_transition_evidence')
    return value


def projection(ctx):
    return deepcopy(ctx.get('state_projection') or legacy(ctx))


def frozen(state):
    return state['lifecycle']=='closed' or state['ownership']!='assistant' or state.get('manual_assistant_frozen',False)


def arrived(previous,topic,public_consumer_arrived):
    value=deepcopy(previous) if previous else initial(topic)
    # A closed conversation remains closed. Receipt of a message is not resolution/reopening.
    if previous and public_consumer_arrived and value['lifecycle']!='closed':value['lifecycle']='active'
    if value['intent_state']:value['intent_state']['current']=False
    return value


def transition(previous,command,topic=None,intent=None):
    if command in HANDOFF_OWNERSHIP:
        before,after=HANDOFF_OWNERSHIP[command]
        if previous['ownership'] not in before or previous['lifecycle']=='closed':
            raise Failure(409,'当前处理权或会话阶段不适用此接续操作；机器人没有恢复。','version_conflict')
        value=deepcopy(previous);value['ownership']=after or previous['ownership'];value['tracking']='owned_local_state_only';return value
    if command not in ALLOWED or previous['lifecycle'] not in ALLOWED[command][0]:
        raise Failure(409,'此操作不适用于当前会话阶段；原状态未覆盖。','version_conflict')
    value=deepcopy(previous);value['lifecycle']=ALLOWED[command][1];value['tracking']='owned_local_state_only'
    if topic is not None:
        if not topic.strip():raise Failure(422,'复核主题不能仅为空白。')
        value['topic']=topic
    if intent is not None:value['intent_state']=deepcopy(intent)
    if command=='update_topic' and value==previous:raise Failure(422,'当前主题和意图没有变化，请先核对原话。')
    return value


def public_fields(state):
    return dict(lifecycle=state['lifecycle'],ownership=state['ownership'],assistant_frozen=frozen(state),
        topic=state['topic'],intent_state=deepcopy(state['intent_state']))
