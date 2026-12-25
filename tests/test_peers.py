from ipfs_node.peers import PeerRegistry


def test_peer_discovery():
    peers = PeerRegistry('http://node1:8000', 'http://node2:8000')
    assert peers.add('http://node3:8000')
    assert not peers.add('http://node3:8000/')
    assert not peers.add('http://node1:8000')
    assert not peers.add('invalid')
    assert peers.all() == ['http://node2:8000', 'http://node3:8000']


def test_invalid_addresses():
    peers = PeerRegistry('http://node1:8000')
    for url in ('http://node:abc', 'http://node:99999', 'http://node:0',
                'http://[broken', 'http://node:', 'http://node/path',
                'http://user@node', 'http://node?', 'http://no de',
                'http://[::1]junk:8000', None):
        assert not peers.add(url), url
    assert peers.all() == []


def test_normalized_addresses():
    peers = PeerRegistry('http://NODE1:8000/')
    assert peers.own_url == 'http://node1:8000'
    assert not peers.add('http://NODE1:8000')
    assert peers.add('http://NODE2:80/')
    assert not peers.add('http://node2')
    assert peers.add('http://[0:0:0:0:0:0:0:1]:8000')
    assert not peers.add('http://[::1]:8000/')
    assert peers.all() == ['http://[::1]:8000', 'http://node2']
