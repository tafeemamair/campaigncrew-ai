from uuid import uuid4
import hashlib
import json
from .models import Brief, Message, now
from .providers import AgentExecutionProvider, CommunicationProvider
from .validation import validate_concept, validate_copy


def run_campaign(brief: Brief, execution: AgentExecutionProvider, communication: CommunicationProvider, max_revisions: int = 2, *, evidence=None, output_guard=None, campaign_id=None):
    if type(max_revisions) is not int or not 0 <= max_revisions <= 2:
        raise ValueError('Revision limit must be 0–2')
    campaign_id = campaign_id or str(uuid4())
    logs = []
    revisions = 0
    feedback = None
    execution_mode = getattr(execution, 'mode', 'custom_unverified')
    communication_mode = getattr(communication, 'mode', 'custom_unverified')
    mode = execution_mode if execution_mode == communication_mode else f'{execution_mode}+{communication_mode}'
    emit = evidence or (lambda event: None)
    guard = output_guard or (lambda value: None)
    def digest(value):
        return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
    def acknowledge():
        complete = getattr(communication, 'complete', None)
        if complete:
            complete()
    def exchange(sender, recipient, kind, payload):
        message = Message.create(campaign_id,sender,recipient,kind,payload)
        communication.send(message)
        received = communication.receive(campaign_id,recipient)
        if received != message:
            raise ValueError('Unexpected message')
        logs.append(received.to_dict())
        emit({'event':'handoff_correlated','campaign_id':campaign_id,'message_id':received.message_id,'sender':sender,'recipient':recipient,'kind':kind,'payload_sha256':digest(received.payload)})
        return received.payload
    try:
        while True:
            concept = validate_concept(execution.execute('visual', brief, {'feedback': feedback, 'campaign_id':campaign_id}))
            guard(concept)
            if concept['brand']!=brief.brand:
                raise ValueError('Visual brand mismatch')
            emit({'event':'concept_validated','campaign_id':campaign_id,'sha256':digest(concept)})
            acknowledge()
            shared = exchange('visual','copy','concept',concept)
            copy = validate_copy(execution.execute('copy',brief,{'concept': shared,'campaign_id':campaign_id}))
            guard(copy)
            emit({'event':'copy_validated','campaign_id':campaign_id,'sha256':digest(copy),'input_concept_sha256':digest(shared),'feedback_sha256':digest(copy['feedback'])})
            acknowledge()
            feedback = exchange('copy','visual','feedback',copy['feedback'])
            if type(feedback['revise']) is not bool:
                raise ValueError('Invalid feedback')
            revision_required = feedback['revise'] or copy['headline']!=concept['headline']
            if not revision_required or revisions >= max_revisions:
                acknowledge()
                break
            revisions += 1
        topics = ('Introduction','Audience problem','Product benefit','How it works','Use case','Reminder','Call to action')
        calendar = [{'day': d, 'platform': brief.platforms[(d-1)%len(brief.platforms)], 'topic': topics[(d-1)%len(topics)], 'caption': copy['captions'][(d-1)%len(copy['captions'])]} for d in range(1,brief.duration+1)]
        if not all(isinstance(copy.get(k),str) and copy[k] for k in ('headline','cta')) or not copy['hashtags'] or not concept['palette']:
            raise ValueError('Invalid deliverables')
        return {'campaign_id':campaign_id,'status':'pending_human_approval','mode':mode,'execution_provider':execution_mode,'communication_provider':communication_mode,'created_at':now(),'revision_count':revisions,'alignment_resolved':not revision_required,'visual_concept':concept,'copy':copy,'calendar':calendar,'logs':logs,'strategy':{'objective':brief.objective,'duration_days':brief.duration,'audience':brief.audience}}
    except Exception as exc:
        return {'campaign_id':campaign_id,'status':'failed','mode':mode,'execution_provider':execution_mode,'communication_provider':communication_mode,'revision_count':revisions,'logs':logs,'error_type':type(exc).__name__}
