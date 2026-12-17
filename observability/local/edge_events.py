"""Convert completed Caddy API access events to one timed edge span and correlated log."""
import json
import re
import secrets
import socket
import time
import urllib.request
import uuid

def attr(key, value):
    return {'key':key,'value':{'stringValue':str(value)}}

def encode(event):
    service=event['service_name']
    method=event['request_method']
    status=int(event['status'])
    if not re.fullmatch(r'(?:praxis[-_]|domainry-)[a-z_-]{2,40}',service) or method not in {'GET','PUT','POST','PATCH','DELETE','OPTIONS','HEAD'}:
        raise ValueError('invalid service or method')
    trace=uuid.UUID(event['request_id']).hex
    span=secrets.token_hex(8)
    end=int(event['ts']*1e9)
    duration=int(event['duration']*1e9)
    if not 100<=status<=599 or not 0<=duration<86400*10**9:
        raise ValueError('invalid HTTP event')
    resource={'attributes':[attr('service.name',service),attr('service.namespace','praxis-local')]}
    common={'traceId':trace,'spanId':span}
    body=dict(trace_id=trace,method=method,status=status,duration_ms=round(duration/1e6,3),source='edge')
    record=dict(common,timeUnixNano=str(end),severityText='ERROR' if status>=500 else 'INFO',
                body={'stringValue':json.dumps(body,separators=(',',':'))})
    timing=dict(common,name=method+' '+service+' (edge)',kind=2,
                startTimeUnixNano=str(end-duration),endTimeUnixNano=str(end),
                attributes=[attr('http.request.method',method),attr('http.response.status_code',status),attr('source','edge')],
                status={'code':2 if status>=500 else 0})
    return {'traces':{'resourceSpans':[{'resource':resource,'scopeSpans':[{'spans':[timing]}]}]},
            'logs':{'resourceLogs':[{'resource':resource,'scopeLogs':[{'logRecords':[record]}]}]}}

if __name__=='__main__':
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    sock.bind(('0.0.0.0',9200))
    last_error=0
    while True:
        try:
            payload=encode(json.loads(sock.recv(16384)))
            for kind,batch in payload.items():
                request=urllib.request.Request('http://otel-collector:4318/v1/'+kind,
                    data=json.dumps(batch).encode(),headers={'Content-Type':'application/json'})
                with urllib.request.urlopen(request,timeout=2) as result:
                    result.read()
        except (OSError,KeyError,TypeError,ValueError,OverflowError) as err:
            if time.monotonic()-last_error>10:
                print('Rejected event or failed OTLP export',type(err).__name__,flush=True)
                last_error=time.monotonic()
