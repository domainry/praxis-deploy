"""Verify or rebind services sharing the local Compose Node network."""
import argparse
import json
import subprocess


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def stale_services(node, services):
    return [name for name, state in services.items()
            if not state or state['HostConfig']['NetworkMode'] != 'container:' + node
            or not state['State']['Running']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'repair', 'update'])
    parser.add_argument('options', nargs=argparse.REMAINDER, help='docker compose project options')
    args = parser.parse_args()
    compose = ['docker', 'compose', *args.options]
    config = json.loads(run(*compose, 'config', '--format', 'json'))['services']
    shared = [key for key, svc in config.items() if svc.get('network_mode') == 'service:node']
    if not shared:
        parser.error('No services share the Node network in this Compose configuration')

    def inspect(name):
        identifier = run(*compose, 'ps', '--all', '-q', name)
        if not identifier:
            return None
        if len(identifier.splitlines()) != 1:
            parser.error(f'Expected one {name} container')
        return json.loads(run('docker', 'inspect', identifier))[0]

    def check():
        node = inspect('node')
        if not node or not node['State']['Running']:
            parser.error('Node is not running')
        return stale_services(node['Id'], {name: inspect(name) for name in shared})

    up = [*compose, 'up', '-d', '--no-deps', '--pull', 'never', '--wait']
    if args.action == 'update':
        subprocess.run([*up, 'node'], check=True)
    mismatches = check()
    if mismatches and args.action != 'check':
        subprocess.run([*up, '--force-recreate', *mismatches], check=True)
        mismatches = check()
    if mismatches:
        parser.error('Services detached from current Node: ' + ', '.join(mismatches))
    print('Sharing current Node network: ' + ', '.join(shared))


if __name__ == '__main__':
    main()
