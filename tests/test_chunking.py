import pytest
from ipfs_node.chunking import (split_chunks, calculate_cid, make_manifest,
                                manifest_bytes, assemble_file)


def test_split_chunks():
    assert split_chunks(b'abcdefghij', 4) == [b'abcd', b'efgh', b'ij']


def test_empty_file():
    assert split_chunks(b'', 4) == []
    assert assemble_file({'chunks': []}, lambda cid: b'') == b''


def test_invalid_chunk_size():
    with pytest.raises(ValueError):
        split_chunks(b'a', 0)


def test_cid():
    assert calculate_cid(b'hello') == '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824'
    assert calculate_cid(b'hello') != calculate_cid(b'Hello')


def test_assemble_file():
    original = b'abcdabcdxyz'
    chunks = split_chunks(original, 4)
    blocks = {calculate_cid(chunk): chunk for chunk in chunks}
    manifest = make_manifest(chunks)
    assert len(blocks) == 2  # Repeated chunks share one CID.
    assert assemble_file(manifest, blocks.__getitem__) == original


def test_manifest_order():
    assert calculate_cid(manifest_bytes(make_manifest([b'a', b'b']))) != calculate_cid(
        manifest_bytes(make_manifest([b'b', b'a'])))


def test_corrupt_block():
    with pytest.raises(ValueError):
        assemble_file(make_manifest([b'abc']), lambda cid: b'changed')
