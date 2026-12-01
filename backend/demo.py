import json
from .models import Brief
from .agents import FixtureExecution
from .providers import LocalTestCommunication
from .workflow import run_campaign


def demo():
    brief = Brief('Creator Retention Coach','Creator analytics','Improve content retention','Video creators','Helpful and professional',('#18243D','#FFB347'),('Instagram','LinkedIn'),7)
    return run_campaign(brief, FixtureExecution(), LocalTestCommunication())


if __name__ == '__main__':
    print(json.dumps(demo(), indent=2, ensure_ascii=True))
