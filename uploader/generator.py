import random


def generate_image(seed: int) -> bytes:
    """Generate an SVG image without reading a file from disk."""
    rng = random.Random(seed)
    colors = ['#336699', '#dd8844', '#66aa88', '#aa66aa', '#e3b341']
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480">',
             '<rect width="640" height="480" fill="#f2f2f2"/>']
    for _ in range(35):
        x, y = rng.randint(0, 640), rng.randint(0, 480)
        radius = rng.randint(10, 70)
        color = rng.choice(colors)
        parts.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}" opacity="0.7"/>')
    parts.append('</svg>')
    return '\n'.join(parts).encode('utf-8')
