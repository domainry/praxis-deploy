"""Convert completed Caddy API access events to one timed edge span and correlated log.

P0-03 & P0-04 improvements:
- Validates W3C traceparent (00-<32hex>-<16hex>-<2hex>); rejects invalid or all-zero external
  traceparent headers to prevent spoofing or duplicate root spans.
- Preserves parentSpanId when valid upstream traceparent is supplied (prevents duplicate root spans on retries).
- Emits unified resource attributes: service.name, service.namespace, deployment.environment, service.version.
- Enforces field allowlist on structured logs so Authorization/Cookie/DSN/secrets never leak.
"""
import json
import os
import re
import secrets
import socket
import time
import urllib.request
import uuid

TRACEPARENT_RE = re.compile(r'^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$')
ALL_ZERO_TRACE = '0' * 32
ALL_ZERO_SPAN = '0' * 16


def attr(key, value):
    return {'key': key, 'value': {'stringValue': str(value)}}


def parse_traceparent(raw):
    if not isinstance(raw, str):
        return None, None
    match = TRACEPARENT_RE.fullmatch(raw.strip().lower())
    if not match:
        return None, None
    trace_id, parent_span_id, _flags = match.groups()
    if trace_id == ALL_ZERO_TRACE or parent_span_id == ALL_ZERO_SPAN:
        return None, None
    return trace_id, parent_span_id


def encode(event):
    service = event['service_name']
    method = event['request_method']
    status = int(event['status'])
    if not re.fullmatch(r'(?:praxis[-_]|domainry-)[a-z_-]{2,40}', service) or method not in {'GET', 'PUT', 'POST', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'}:
        raise ValueError('invalid service or method')
    request_id = str(event['request_id'])
    trace_id, parent_span_id = parse_traceparent(event.get('traceparent'))
    if trace_id is None:
        trace_id = uuid.UUID(request_id).hex
    span_id = secrets.token_hex(8)
    end = int(event['ts'] * 1e9)
    duration = int(event['duration'] * 1e9)
    if not 100 <= status <= 599 or not 0 <= duration < 86400 * 10**9:
        raise ValueError('invalid HTTP event')

    env_name = os.environ.get('PRAXIS_ENV', 'local')
    service_version = str(event.get('service_version') or os.environ.get('PRAXIS_VERSION', '0.1.4'))
    tenant_id = str(event.get('tenant_id') or 'tenant-default')
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}', tenant_id):
        tenant_id = 'tenant-default'

    resource = {
        'attributes': [
            attr('service.name', service),
            attr('service.namespace', 'praxis-local'),
            attr('deployment.environment', env_name),
            attr('service.version', service_version),
            attr('praxis.tenant_id', tenant_id),
        ]
    }
    common = {'traceId': trace_id, 'spanId': span_id}
    # Allowlist-only structured log body (no Authorization, Cookie, DSN, query strings, or bodies)
    body = {
        'timestamp': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(end / 1e9)),
        'level': 'ERROR' if status >= 500 else ('WARN' if status >= 400 else 'INFO'),
        'service_name': 'praxis-edge',
        'target_service': service,
        'service_version': service_version,
        'env': env_name,
        'tenant_id': tenant_id,
        'request_id': request_id,
        'trace_id': trace_id,
        'span_id': span_id,
        'error_code': f'http_{status}' if status >= 400 else '',
        'method': method,
        'http_status': status,
        'duration_ms': round(duration / 1e6, 3),
        'source': 'edge',
    }
    record = dict(
        common,
        timeUnixNano=str(end),
        severityText=body['level'],
        body={'stringValue': json.dumps(body, separators=(',', ':'))},
    )
    timing = dict(
        common,
        name=method + ' ' + service + ' (edge)',
        kind=2,
        startTimeUnixNano=str(end - duration),
        endTimeUnixNano=str(end),
        attributes=[
            attr('http.request.method', method),
            attr('http.response.status_code', status),
            attr('request.id', request_id),
            attr('praxis.tenant_id', tenant_id),
            attr('source', 'edge'),
        ],
        status={'code': 2 if status >= 500 else 0},
    )
    if parent_span_id:
        timing['parentSpanId'] = parent_span_id
    emit_spans = os.environ.get('PRAXIS_EDGE_EMIT_SPANS', 'true').strip().lower() not in {'0', 'false', 'no'}
    result = {
        'logs': {'resourceLogs': [{'resource': resource, 'scopeLogs': [{'logRecords': [record]}]}]},
    }
    if emit_spans:
        result['traces'] = {'resourceSpans': [{'resource': resource, 'scopeSpans': [{'spans': [timing]}]}]}
    return result


if __name__ == '__main__':
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('0.0.0.0', 9200))
    last_error = 0
    while True:
        try:
            payload = encode(json.loads(sock.recv(16384)))
            for kind, batch in payload.items():
                request = urllib.request.Request(
                    'http://otel-collector:4318/v1/' + kind,
                    data=json.dumps(batch).encode(),
                    headers={'Content-Type': 'application/json'},
                )
                with urllib.request.urlopen(request, timeout=2) as result:
                    result.read()
        except (OSError, KeyError, TypeError, ValueError, OverflowError) as err:
            if time.monotonic() - last_error > 10:
                print('Rejected event or failed OTLP export', type(err).__name__, flush=True)
                last_error = time.monotonic()
