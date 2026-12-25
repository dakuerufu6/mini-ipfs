import logging
import time
from contextlib import asynccontextmanager
from threading import Event, Thread

import httpx
from fastapi import HTTPException, UploadFile, File, Response, Request
from pydantic import BaseModel

from common.docs import create_app
from ipfs_node import storage
from ipfs_node.chunking import (split_chunks, calculate_cid, make_manifest,
                                manifest_bytes, assemble_file, valid_cid)
from ipfs_node.peers import registry

log = logging.getLogger(__name__)
TIMEOUT = 5.0


class Manifest(BaseModel):
    chunks: list[str]


class Peer(BaseModel):
    url: str


def check_cid(cid: str):
    if not valid_cid(cid):
        raise HTTPException(400, 'Invalid CID')


def check_manifest(cid: str, manifest: dict):
    if (not isinstance(manifest, dict) or set(manifest) != {'chunks'} or not isinstance(manifest['chunks'], list)
            or not all(isinstance(item, str) and valid_cid(item) for item in manifest['chunks'])
            or calculate_cid(manifest_bytes(manifest)) != cid):
        raise ValueError('Invalid manifest')


def read_local_block(cid: str) -> bytes | None:
    data = storage.get_block(cid)
    if data is not None and calculate_cid(data) == cid:
        return data
    return None


def read_local_manifest(cid: str) -> dict | None:
    manifest = storage.get_manifest(cid)
    try:
        check_manifest(cid, manifest)
    except ValueError:
        return None
    return manifest


def fetch_block(cid: str) -> bytes:
    data = read_local_block(cid)
    if data is not None:
        return data
    for peer in registry.all():
        try:
            # Internal endpoints only read local data: no request loops.
            response = httpx.get(f'{peer}/internal/blocks/{cid}', timeout=TIMEOUT, trust_env=False)
            response.raise_for_status()
            if calculate_cid(response.content) != cid:
                continue
            storage.save_block(cid, response.content)
            return response.content
        except httpx.HTTPError:
            continue
    raise HTTPException(404, f'Block not found: {cid}')


def fetch_manifest(cid: str) -> dict:
    manifest = read_local_manifest(cid)
    if manifest is not None:
        return manifest
    for peer in registry.all():
        try:
            response = httpx.get(f'{peer}/internal/manifests/{cid}', timeout=TIMEOUT, trust_env=False)
            response.raise_for_status()
            manifest = response.json()
            check_manifest(cid, manifest)
            storage.save_manifest(cid, manifest)
            return manifest
        except (httpx.HTTPError, ValueError, TypeError):
            continue
    raise HTTPException(404, f'Manifest not found: {cid}')


def replicate(peer: str, cid: str, manifest: dict, blocks: list[tuple[str, bytes]]) -> bool:
    try:
        with httpx.Client(timeout=TIMEOUT, trust_env=False) as client:
            for block_cid, block in blocks:
                response = client.put(f'{peer}/internal/blocks/{block_cid}', content=block)
                response.raise_for_status()
            response = client.put(f'{peer}/internal/manifests/{cid}', json=manifest)
            response.raise_for_status()
        return True
    except httpx.HTTPError as error:
        log.warning('Replication to %s failed: %s', peer, error)
        return False


def discover_and_sync():
    # Contact seed nodes, announce ourselves, and learn their peers.
    # A new node only needs one known address, not a preconfigured list of all nodes.
    for peer in registry.all():
        try:
            response = httpx.post(f'{peer}/internal/peers', json={'url': registry.own_url}, timeout=TIMEOUT, trust_env=False)
            response.raise_for_status()
            for url in response.json()['peers']:
                registry.add(url)
            # Pull existing files and repair missing or damaged copies.
            response = httpx.get(f'{peer}/internal/manifests', timeout=TIMEOUT, trust_env=False)
            response.raise_for_status()
            for cid in response.json()['cids']:
                if not valid_cid(cid):
                    continue
                try:
                    manifest = fetch_manifest(cid)
                    for block_cid in set(manifest['chunks']):
                        fetch_block(block_cid)
                except HTTPException:
                    continue
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            log.debug('Peer %s unavailable: %s', peer, error)


def sync_loop(stop: Event):
    while not stop.is_set():
        try:
            discover_and_sync()
        except Exception:
            log.exception('Synchronization failed')
        stop.wait(5)


@asynccontextmanager
async def lifespan(app):
    for attempt in range(30):
        try:
            storage.initialize()
            break
        except Exception:
            if attempt == 29:
                raise
            time.sleep(1)
    stop = Event()
    worker = Thread(target=sync_loop, args=(stop,), daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=1)


app = create_app('Mini IPFS Node')
app.router.lifespan_context = lifespan


@app.get('/health')
def health():
    with storage.connect() as conn:
        conn.execute('SELECT 1')
    return {'status': 'ok', 'node': registry.own_url}


@app.put('/files', status_code=201)
def upload_file(file: UploadFile = File(...)):
    data = file.file.read()
    chunks = split_chunks(data)
    manifest = make_manifest(chunks)
    cid = calculate_cid(manifest_bytes(manifest))
    blocks = list({calculate_cid(chunk): chunk for chunk in chunks}.items())
    storage.save_file(cid, manifest, blocks)
    replicated_to, failed_peers = [], []
    for peer in registry.all():
        if replicate(peer, cid, manifest, blocks):
            replicated_to.append(peer)
        else:
            failed_peers.append(peer)
    return {'cid': cid, 'size': len(data), 'chunks': len(chunks),
            'replicated_to': replicated_to, 'failed_peers': failed_peers}


@app.get('/files/{cid}', response_class=Response)
def download_file(cid: str):
    check_cid(cid)
    manifest = fetch_manifest(cid)
    try:
        data = assemble_file(manifest, fetch_block)
    except ValueError as error:
        raise HTTPException(500, str(error)) from error
    return Response(data, media_type='application/octet-stream',
                    headers={'Content-Disposition': f'attachment; filename="{cid}"'})


@app.get('/manifests/{cid}')
def get_manifest(cid: str):
    check_cid(cid)
    return fetch_manifest(cid)


@app.get('/blocks/{cid}', response_class=Response)
def get_block(cid: str):
    check_cid(cid)
    return Response(fetch_block(cid), media_type='application/octet-stream')


@app.get('/peers')
def get_peers():
    return {'node': registry.own_url, 'peers': registry.all()}


@app.post('/internal/peers', include_in_schema=False)
def register_peer(peer: Peer):
    registry.add(peer.url)
    return {'peers': registry.all()}


@app.get('/internal/manifests', include_in_schema=False)
def list_local_manifests():
    return {'cids': storage.list_manifests()}


@app.get('/internal/blocks/{cid}', include_in_schema=False)
def local_block(cid: str):
    check_cid(cid)
    data = read_local_block(cid)
    if data is None:
        raise HTTPException(404, 'Block missing or invalid locally')
    return Response(data, media_type='application/octet-stream')


@app.get('/internal/manifests/{cid}', include_in_schema=False)
def local_manifest(cid: str):
    check_cid(cid)
    manifest = read_local_manifest(cid)
    if manifest is None:
        raise HTTPException(404, 'Manifest missing or invalid locally')
    return manifest


@app.put('/internal/blocks/{cid}', include_in_schema=False)
async def receive_block(cid: str, request: Request):
    check_cid(cid)
    data = await request.body()
    if calculate_cid(data) != cid:
        raise HTTPException(400, 'Block does not match CID')
    storage.save_block(cid, data)
    return {'cid': cid}


@app.put('/internal/manifests/{cid}', include_in_schema=False)
def receive_manifest(cid: str, manifest: Manifest):
    check_cid(cid)
    data = manifest.model_dump()
    try:
        check_manifest(cid, data)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if any(read_local_block(block_cid) is None for block_cid in set(data['chunks'])):
        raise HTTPException(409, 'Some blocks are missing or invalid')
    storage.save_manifest(cid, data)
    return {'cid': cid}
