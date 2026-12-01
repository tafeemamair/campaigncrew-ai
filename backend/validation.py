import re


def _text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 4000


def _texts(value):
    return isinstance(value, list) and 0 < len(value) <= 100 and all(_text(v) for v in value)


def validate_concept(value):
    if not isinstance(value, dict) or not all(_text(value.get(k)) for k in ('brand','layout','headline','tone','rationale')):
        raise ValueError('Invalid concept')
    palette = value.get('palette')
    if not _texts(palette) or any(not re.fullmatch(r'#[0-9a-fA-F]{6}', x) for x in palette):
        raise ValueError('Invalid palette')
    return {k: value[k] for k in ('brand','layout','headline','tone','rationale','palette')}


def validate_copy(value):
    if not isinstance(value, dict) or not all(_text(value.get(k)) for k in ('headline','cta')) or not all(_texts(value.get(k)) for k in ('captions','hashtags')):
        raise ValueError('Invalid copy')
    feedback = value.get('feedback')
    if not isinstance(feedback, dict) or type(feedback.get('revise')) is not bool or not _text(feedback.get('headline')) or feedback['headline'] != value['headline']:
        raise ValueError('Invalid feedback')
    return {**{k:value[k] for k in ('headline','cta','captions','hashtags')}, 'feedback':{k:feedback[k] for k in ('revise','headline')}}
