"""Local, user-controlled prompt composition helpers."""
import random

RANDOM_STYLES = (
    "photorealistic editorial photography", "stylized 3D illustration", "cinematic concept art",
    "clean product visualization", "hand-painted fantasy artwork", "minimal architectural render",
)
RANDOM_LIGHTING = (
    "soft natural window light", "warm golden-hour light", "dramatic rim lighting",
    "large diffused studio lighting", "overcast daylight with soft shadows", "high-contrast cinematic lighting",
)
RANDOM_COMPOSITIONS = (
    "centered subject with clear silhouette", "three-quarter view with balanced negative space",
    "wide composition with foreground and background depth", "close detail shot with the full subject visible",
    "simple uncluttered composition", "low camera angle with a strong focal point",
)


def expand_prompt(base, *, style="", lighting="", composition="", camera="", materials=""):
    parts = [str(base or "").strip()]
    parts.extend(str(value).strip() for value in (style, lighting, composition, camera, materials) if str(value or "").strip())
    cleaned = []
    seen = set()
    for part in parts:
        key = part.casefold().rstrip(".")
        if key and key not in seen:
            cleaned.append(part.rstrip(". "))
            seen.add(key)
    return ". ".join(cleaned)


def randomize_prompt(base, *, seed=None):
    rng = random.Random(seed)
    return expand_prompt(base, style=rng.choice(RANDOM_STYLES), lighting=rng.choice(RANDOM_LIGHTING),
                         composition=rng.choice(RANDOM_COMPOSITIONS))
