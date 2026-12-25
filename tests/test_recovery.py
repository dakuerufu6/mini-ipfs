from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import HTTPException

from ipfs_node import main, storage
from ipfs_node.chunking import calculate_cid, make_manifest, manifest_bytes


@pytest.fixture
def copies(monkeypatch):
    blocks, manifests = {}, {}
    monkeypatch.setattr(storage, 'get_block', blocks.get)
    monkeypatch.setattr(storage, 'get_manifest', manifests.get)
    monkeypatch.setattr(storage, 'save_block', blocks.__setitem__)
    monkeypatch.setattr(storage, 'save_manifest', manifests.__setitem__)
    monkeypatch.setattr(main, 'registry', SimpleNamespace(all=lambda: ['http://peer1', 'http://peer2']))
    return blocks, manifests


def test_valid_local_copy(copies, monkeypatch):
    blocks, manifests = copies
    block = b'original'
    block_cid = calculate_cid(block)
    manifest = make_manifest([block])
    cid = calculate_cid(manifest_bytes(manifest))
    blocks[block_cid] = block
    manifests[cid] = manifest
    get = MagicMock(side_effect=AssertionError('Network must not be used'))
    monkeypatch.setattr(main.httpx, 'get', get)
    assert main.download_file(cid).body == block
    get.assert_not_called()


def test_repair_corrupted_file(copies, monkeypatch):
    blocks, manifests = copies
    block = b'original'
    block_cid = calculate_cid(block)
    manifest = make_manifest([block])
    cid = calculate_cid(manifest_bytes(manifest))
    blocks[block_cid] = b'corrupt'
    manifests[cid] = {'chunks': []}

    def get(url, **kwargs):
        request = httpx.Request('GET', url)
        if '/manifests/' in url:
            data = {'chunks': []} if 'peer1' in url else manifest
            return httpx.Response(200, json=data, request=request)
        data = b'corrupt' if 'peer1' in url else block
        return httpx.Response(200, content=data, request=request)

    monkeypatch.setattr(main.httpx, 'get', get)
    assert main.download_file(cid).body == block
    assert blocks[block_cid] == block
    assert manifests[cid] == manifest


def test_internal_endpoints_reject_bad_copies(copies):
    blocks, manifests = copies
    block_cid = calculate_cid(b'original')
    cid = calculate_cid(manifest_bytes({'chunks': [block_cid]}))
    blocks[block_cid] = b'corrupt'
    manifests[cid] = {'chunks': []}
    for handler, key in ((main.local_block, block_cid), (main.local_manifest, cid)):
        with pytest.raises(HTTPException) as error:
            handler(key)
        assert error.value.status_code == 404


def test_no_valid_peer_copy(copies, monkeypatch):
    blocks, _ = copies
    cid = calculate_cid(b'original')
    blocks[cid] = b'corrupt'
    monkeypatch.setattr(main.httpx, 'get', lambda url, **kw: httpx.Response(
        200, content=b'also corrupt', request=httpx.Request('GET', url)))
    with pytest.raises(HTTPException) as error:
        main.fetch_block(cid)
    assert error.value.status_code == 404
    assert blocks[cid] == b'corrupt'


def test_manifest_requires_valid_blocks(copies):
    blocks, manifests = copies
    block_cid = calculate_cid(b'original')
    manifest = {'chunks': [block_cid]}
    cid = calculate_cid(manifest_bytes(manifest))
    blocks[block_cid] = b'corrupt'
    with pytest.raises(HTTPException) as error:
        main.receive_manifest(cid, main.Manifest(**manifest))
    assert error.value.status_code == 409
    assert cid not in manifests
    blocks[block_cid] = b'original'
    assert main.receive_manifest(cid, main.Manifest(**manifest)) == {'cid': cid}
    assert manifests[cid] == manifest


def test_storage_uses_upserts(monkeypatch):
    connect = MagicMock()
    conn = connect.return_value.__enter__.return_value
    cursor = conn.cursor.return_value.__enter__.return_value
    monkeypatch.setattr(storage, 'connect', connect)
    block = b'original'
    block_cid = calculate_cid(block)
    manifest = make_manifest([block])
    cid = calculate_cid(manifest_bytes(manifest))
    storage.save_file(cid, manifest, [(block_cid, block)])
    storage.save_block(block_cid, block)
    storage.save_manifest(cid, manifest)
    for query in (cursor.executemany.call_args.args[0], cursor.execute.call_args.args[0],
                  *[call.args[0] for call in conn.execute.call_args_list]):
        assert 'ON CONFLICT (cid) DO UPDATE' in query
        assert 'IS DISTINCT FROM EXCLUDED.data' in query
