"""Local configuration readiness only. Never contacts a provider."""
import json
import os
import shutil
from pathlib import Path

LYZR_FIELDS=('LYZR_API_KEY','LYZR_USER_ID','LYZR_VISUAL_AGENT_ID','LYZR_COPY_AGENT_ID')


def read_config(path=Path('.env'), environ=None):
    environ = os.environ if environ is None else environ
    values = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            name,sep,raw=line.partition('=')
            name=name.strip()
            if sep and name in LYZR_FIELDS:
                if name in values:
                    raise ValueError('Duplicate Lyzr configuration field')
                values[name]=raw.strip().strip('"').strip("'")
    return {name:environ.get(name) or values.get(name,'') for name in LYZR_FIELDS}


def readiness(path=Path('.env'), environ=None):
    values=read_config(path,environ)
    present={name:bool(value.strip()) for name,value in values.items()}
    distinct=bool(present['LYZR_VISUAL_AGENT_ID'] and present['LYZR_COPY_AGENT_ID'] and values['LYZR_VISUAL_AGENT_ID']!=values['LYZR_COPY_AGENT_ID'])
    return {'lyzr':{'fields_present':present,'distinct_agent_ids':distinct,'configured':all(present.values()) and distinct,'live_verified':False},'finch':{'mcp_connection':'owner_dashboard_configuration_required','live_verified':False},'adal':{'cli_on_path':shutil.which('adal') is not None,'live_verified':False}}


if __name__=='__main__':
    print(json.dumps(readiness(),indent=2))
