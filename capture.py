#!/usr/bin/env python3
"""Фиксация диагностики и проверки исправленного живого приложения."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

base = Path(__file__).resolve().parent
kubectl = str(base.parent/'12-kubernetes-03-run-applications/bin/kubectl')
os.environ['KUBECONFIG'] = str(base/'.kubeconfig')
stage = sys.argv[1]
output = []


def run(command, expected=0, shown=None):
    prompt = '$ ' + (shown or shlex.join(['kubectl' if x==kubectl else x for x in command]))
    print(prompt,flush=True)
    result = subprocess.run(command,cwd=base,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=40)
    print(result.stdout,flush=True)
    output.append(prompt+'\n'+result.stdout)
    if result.returncode!=expected:
        raise SystemExit(f'Unexpected exit {result.returncode}; expected {expected}')
    if expected:
        message=f'[exit={result.returncode}, expected={expected}]\n'
        print(message,flush=True)
        output.append(message)
    return result.stdout


def k(*args, expected=0):
    return run([kubectl,*args],expected=expected)


if stage=='01-before':
    k('-n','web','get','deployments,pods','-o','wide')
    k('-n','data','get','deployments,pods,services','-o','wide')
    logs=k('-n','web','logs','-l','app=web-consumer','--tail=3','--prefix=true')
    if "Couldn't resolve host 'auth-db'" not in logs:
        raise SystemExit('Original DNS failure was not reproduced')
elif stage=='02-diagnosis':
    k('-n','data','get','endpointslices','-l','kubernetes.io/service-name=auth-db')
    k('-n','web','get','service')
    k('-n','web','exec','deployment/web-consumer','--','cat','/etc/resolv.conf')
    k('-n','web','exec','deployment/web-consumer','--','curl','-sSI','--connect-timeout','3','--max-time','10','http://auth-db/',expected=6)
    response=k('-n','web','exec','deployment/web-consumer','--','curl','-sSI','--connect-timeout','3','--max-time','10','http://auth-db.data.svc.cluster.local/')
    if 'HTTP/1.1 200 OK' not in response:
        raise SystemExit('FQDN HTTP check failed')
elif stage=='03-fix':
    run(['diff','-u','manifests/task-original.yaml','manifests/task-fixed.yaml'],expected=1)
    k('-n','web','rollout','status','deployment/web-consumer','--timeout=30s')
    k('-n','web','rollout','history','deployment/web-consumer')
    k('-n','web','get','deployment','web-consumer','-o','jsonpath={.spec.template.spec.containers[0].command[2]}')
elif stage=='04-after':
    k('-n','web','get','deployments,pods','-o','wide')
    pods=json.loads(subprocess.check_output([kubectl,'-n','web','get','pods','-l','app=web-consumer','-o','json'],text=True))['items']
    pods=[p for p in pods if not p['metadata'].get('deletionTimestamp')]
    assert len(pods)==2
    for pod in pods:
        assert pod['status']['phase']=='Running'
        assert 'auth-db.data.svc.cluster.local' in pod['spec']['containers'][0]['command'][2]
        response=k('-n','web','exec',pod['metadata']['name'],'--','curl','-sS','--connect-timeout','3','--max-time','10','-o','/dev/null','-w','HTTP %{http_code}','http://auth-db.data.svc.cluster.local/')
        if response.strip()!='HTTP 200':
            raise SystemExit('HTTP check failed: '+pod['metadata']['name'])
    command=shlex.join([kubectl,'-n','web','logs','-l','app=web-consumer','--tail=60','--prefix=true'])+" | grep -F 'Welcome to nginx!'"
    run(['bash','-o','pipefail','-c',command],shown=command.replace(kubectl,'kubectl'))
    k('-n','data','logs','deployment/auth-db','--tail=6')
else:
    raise SystemExit('Unknown stage')
(base/'evidence'/(stage+'.txt')).write_text('\n'.join(output))
