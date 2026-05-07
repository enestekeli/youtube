"""
Perceptual hashing utilities (dHash) for visual deduplication.
"""

from __future__ import annotations

from pathlib import Path
from typing import Union

from PIL import Image


def dhash(image_path: Union[str, Path], hash_size: int = 8) -> str:
    """
    Compute dHash (difference hash) and return as hex string.
    """
    image_path = Path(image_path)
    with Image.open(image_path) as img:
        img = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
        pixels = list(img.getdata())

    # Compare adjacent pixels
    bits = []
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            left = pixels[row_start + col]
            right = pixels[row_start + col + 1]
            bits.append(1 if left > right else 0)

    # Convert bits to int
    value = 0
    for bit in bits:
        value = (value << 1) | bit

    # Pad hex string to full length
    hex_len = (hash_size * hash_size + 3) // 4
    return f"{value:0{hex_len}x}"


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """
    Compute Hamming distance between two hex hashes.
    """
    try:
        a = int(hash_a, 16)
        b = int(hash_b, 16)
    except Exception:
        return 999
    return (a ^ b).bit_count()
