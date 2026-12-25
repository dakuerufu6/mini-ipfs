"""Run from the repository root with Docker Desktop running."""
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE1 = 'http://127.0.0.1:8001'
NODE2 = 'http://127.0.0.1:8002'
NODE3 = 'http://127.0.0.1:8004'
UPLOADER = 'http://127.0.0.1:8003'
THIRD_URL = 'http://ipfs-node-3:8000'
# Do not route localhost requests through a system HTTP proxy.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def docker(*args, check=True, capture=False):
    return subprocess.run(['docker', *args], cwd=ROOT, check=check,
                          text=True, capture_output=capture)


def compose(*args, **kwargs):
    return docker('compose', *args, **kwargs)


def request(url, method='GET', data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    with OPENER.open(req, timeout=60) as response:
        return response.read()


def get_json(url):
    return json.loads(request(url))


def wait_for(description, predicate, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except (OSError, ValueError):
            pass
        time.sleep(2)
    raise RuntimeError(f'Timeout: {description}')


def ready(url):
    wait_for(url + '/health', lambda: get_json(url + '/health')['status'] == 'ok')


def upload(url, data):
    boundary = uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="test.bin"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    body += data + f'\r\n--{boundary}--\r\n'.encode()
    return json.loads(request(url + '/files', 'PUT', body,
                              {'Content-Type': f'multipart/form-data; boundary={boundary}'}))


def check_local_copy(url, cid, original):
    manifest = get_json(f'{url}/internal/manifests/{cid}')
    result = b''.join(request(f'{url}/internal/blocks/{block}') for block in manifest['chunks'])
    assert result == original, 'Local replica differs from original'
    return True


def main():
    # Start the two default nodes. Stop the optional node to demonstrate a late join.
    compose('--profile', 'extra', 'stop', 'ipfs-node-3', check=False)
    compose('up', '-d', '--no-build', '--pull', 'never')
    compose('restart', 'ipfs-node-1', 'ipfs-node-2')
    ready(NODE1)
    ready(NODE2)
    ready(UPLOADER)

    original = os.urandom(600 * 1024)
    result = upload(NODE1, original)
    cid = result['cid']
    assert result['chunks'] == 3
    assert 'http://ipfs-node-2:8000' in result['replicated_to'], result
    check_local_copy(NODE2, cid, original)
    print('PASS: upload, chunking and active replication', flush=True)

    container_id = compose('ps', '-q', 'ipfs-node-1', capture=True).stdout.strip()
    assert container_id, 'Node 1 container is missing'
    docker('stop', container_id)
    try:
        assert request(f'{NODE2}/files/{cid}') == original
        print('PASS: node 2 returns the original file while node 1 is stopped', flush=True)
        # Recreate the application process and restart its database to check persistence.
        compose('restart', 'db2', 'ipfs-node-2')
        ready(NODE2)
        assert request(f'{NODE2}/files/{cid}') == original
        print('PASS: data survives database and node restart', flush=True)
    finally:
        compose('start', 'ipfs-node-1')
        ready(NODE1)

    # Create an isolated block on node 1; background manifest sync cannot copy it.
    # Node 2 must fetch it on demand and then keep a local copy.
    block = os.urandom(128)
    block_cid = hashlib.sha256(block).hexdigest()
    request(f'{NODE1}/internal/blocks/{block_cid}', 'PUT', block)
    try:
        request(f'{NODE2}/internal/blocks/{block_cid}')
    except urllib.error.HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError('The test block unexpectedly exists on node 2')
    assert request(f'{NODE2}/blocks/{block_cid}') == block
    assert request(f'{NODE2}/internal/blocks/{block_cid}') == block
    print('PASS: missing block fetched from peer and cached locally', flush=True)

    # Corrupt only the isolated block created above; no existing user data is changed.
    compose('exec', '-T', 'db2', 'psql', '-U', 'ipfs', '-d', 'ipfs',
            '-v', 'ON_ERROR_STOP=1', '-c',
            f"UPDATE blocks SET data = decode('00', 'hex') WHERE cid = '{block_cid}'")
    try:
        request(f'{NODE2}/internal/blocks/{block_cid}')
    except urllib.error.HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError('The corrupted block was returned by the internal endpoint')
    assert request(f'{NODE2}/blocks/{block_cid}') == block
    assert request(f'{NODE2}/internal/blocks/{block_cid}') == block
    print('PASS: corrupted block repaired from peer', flush=True)

    assert THIRD_URL not in get_json(NODE1 + '/peers')['peers']
    compose('--profile', 'extra', 'up', '-d', '--no-build', '--pull', 'never', 'ipfs-node-3')
    ready(NODE3)
    wait_for('node 1 discovers node 3', lambda: THIRD_URL in get_json(NODE1 + '/peers')['peers'])
    wait_for('node 2 discovers node 3', lambda: THIRD_URL in get_json(NODE2 + '/peers')['peers'])
    wait_for('existing file synced to node 3', lambda: check_local_copy(NODE3, cid, original))
    print('PASS: new replica discovered automatically and existing file synchronized', flush=True)

    generated = json.loads(request(UPLOADER + '/generate', 'POST', b''))
    assert generated['filename'].endswith('.svg')
    assert THIRD_URL in generated['replicated_to'], generated
    generated_data = request(f"{NODE1}/files/{generated['cid']}")
    assert generated_data.startswith(b'<svg ')
    check_local_copy(NODE3, generated['cid'], generated_data)
    print('PASS: uploader generates and uploads an image; new node receives it', flush=True)
    print('ALL INTEGRATION CHECKS PASSED', flush=True)


if __name__ == '__main__':
    main()
