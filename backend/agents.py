from .models import Brief


class VisualAgent:
    def create(self, brief: Brief, feedback=None):
        return {'brand': brief.brand, 'palette': list(brief.colors), 'layout': 'Analytics composition with abstract product illustration and clear CTA footer', 'headline': feedback['headline'] if feedback else brief.product, 'tone': brief.tone, 'rationale': f'Focus on {brief.objective} for {brief.audience}'}


class CopyAgent:
    def create(self, brief: Brief, concept):
        headline = f'{brief.product}: {brief.objective}'
        topics = (
            'Start with the audience you want to reach.',
            'Put one clear objective at the center of your next idea.',
            'Shape a message around what your audience cares about.',
            'Give the next campaign a focused creative direction.',
            'Keep the product story clear from first line to final frame.',
            'Choose a useful angle, then build the post around it.',
            'Close the week by turning your objective into a fresh brief.',
        )
        platform_styles = {
            'instagram': lambda topic: f'Creative prompt: {topic} {brief.product} for {brief.audience}.',
            'linkedin': lambda topic: f'For {brief.audience}: {topic} Keep {brief.objective.lower()} as the campaign objective.',
            'tiktok': lambda topic: f'Creator idea: {topic} Bring {brief.product} into a post for {brief.audience}.',
            'x': lambda topic: f'{topic} Product: {brief.product}. Audience: {brief.audience}.',
            'facebook': lambda topic: f'{topic} Explore a campaign for {brief.audience} focused on {brief.objective.lower()}.',
        }
        captions = []
        for day in range(brief.duration):
            topic = topics[day % len(topics)]
            platform = brief.platforms[day % len(brief.platforms)]
            style = platform_styles.get(platform.casefold(), lambda current: f'{current} Plan a {brief.platforms[day % len(brief.platforms)]} post about {brief.product} for {brief.audience}.')
            captions.append(style(topic))

        def hashtag(value):
            words = ''.join(character for character in value.title() if character.isalnum())
            return '#' + words[:40] if words else ''

        hashtags = list(dict.fromkeys(tag for tag in (hashtag(brief.product), hashtag(brief.audience), hashtag(brief.brand), '#CampaignIdeas') if tag))
        return {'headline': headline, 'cta': f'Explore {brief.product}', 'captions': captions, 'hashtags': hashtags, 'feedback': {'revise': concept['headline'] != headline, 'headline': headline}}


class FixtureExecution:
    """Template-only deterministic outputs, not actual AI inference."""
    mode = 'local_fixture'
    def execute(self, agent, brief, context):
        if agent == 'visual':
            return VisualAgent().create(brief, context.get('feedback'))
        if agent == 'copy':
            return CopyAgent().create(brief, context['concept'])
        raise ValueError('Unknown agent')
