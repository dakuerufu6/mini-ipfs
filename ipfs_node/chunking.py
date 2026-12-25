import hashlib
import json
from collections.abc import Callable

CHUNK_SIZE = 256 * 1024


def split_chunks(data: bytes, chunk_size: int = CHUNK_SIZE) -> list[bytes]:
    if chunk_size <= 0:
        raise ValueError('Chunk size must be positive')
    return [data[i:i + chunk_size] for i in range(0, len(data), chunk_size)]


def calculate_cid(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def valid_cid(cid: str) -> bool:
    return isinstance(cid, str) and len(cid) == 64 and all(c in '0123456789abcdef' for c in cid)


def make_manifest(chunks: list[bytes]) -> dict:
    return {'chunks': [calculate_cid(chunk) for chunk in chunks]}


def manifest_bytes(manifest: dict) -> bytes:
    # The same manifest must produce the same bytes on every node.
    return json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode('utf-8')


def assemble_file(manifest: dict, get_block: Callable[[str], bytes]) -> bytes:
    result = []
    for cid in manifest['chunks']:
        block = get_block(cid)
        if calculate_cid(block) != cid:
            raise ValueError(f'Invalid block: {cid}')
        result.append(block)
    return b''.join(result)
