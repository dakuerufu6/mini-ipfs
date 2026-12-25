import os
import secrets

import httpx
from fastapi import HTTPException

from common.docs import create_app
from uploader.generator import generate_image

app = create_app('Mini IPFS Uploader')
IPFS_NODE = os.environ.get('IPFS_NODE', 'http://ipfs-node-1:8000').rstrip('/')


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.post('/generate', status_code=201)
def generate(seed: int | None = None):
    if seed is None:
        seed = secrets.randbelow(2 ** 32)
    image = generate_image(seed)
    filename = f'image-{seed}.svg'
    try:
        response = httpx.put(f'{IPFS_NODE}/files',
                             files={'file': (filename, image, 'image/svg+xml')}, timeout=60, trust_env=False)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise HTTPException(502, 'IPFS node unavailable') from error
    return {'filename': filename, 'seed': seed, **response.json()}
