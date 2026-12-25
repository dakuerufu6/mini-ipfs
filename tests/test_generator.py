from xml.etree import ElementTree
from uploader.generator import generate_image


def test_generated_image():
    data = generate_image(42)
    root = ElementTree.fromstring(data)
    assert root.tag.endswith('svg')
    assert data == generate_image(42)
    assert data != generate_image(43)
