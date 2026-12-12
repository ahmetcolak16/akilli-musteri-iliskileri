"""Akıllı Müşteri İlişkileri arka ucu.

CSV kuralları Alp Eren'in `ml/schema.py` modülünden yeniden kullanılır (tek kaynak).
`ml` paketi depo kök dizininde olduğundan kök dizin içe aktarma yoluna eklenir.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
