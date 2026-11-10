"""Explicit deterministic fallback profiles.

There is no implicit "best effort" mode.  A profile says exactly which asset
classes may be changed, how much geometry/texture reduction is allowed, and
when the original must be preserved for manual review.
"""

from __future__ import annotations

from dataclasses import dataclass, field

KNOWN_COLLISION_TYPES = (
    "bhkBoxShape",
    "bhkSphereShape",
    "bhkCapsuleShape",
    "bhkConvexVerticesShape",
    "bhkPackedNiTriStripsShape",
    "bhkMoppBvTreeShape",
    "bhkTransformShape",
)

TEXT_SEMANTICS = ("sign_text", "ui", "text")


@dataclass(frozen=True)
class FallbackProfile:
    name: str
    description: str
    model_ratios: dict[str, float] = field(default_factory=dict)
    default_model_ratio: float = 0.7
    texture_scales: dict[str, float] = field(default_factory=dict)
    default_texture_scale: float = 0.75
    min_triangles: int = 24
    min_texture_side: int = 64
    allow_skinned: bool = False
    allow_unsupported_shaders: bool = False
    allow_alpha_test: bool = False
    allow_alpha_blend: bool = False
    allow_sign_textures: bool = False
    allow_unknown_collision: bool = False
    require_review: bool = False
    texture_limits: dict = field(default_factory=dict)

    def ratio_for(self, classification: str) -> float:
        return float(self.model_ratios.get(classification,
                                           self.default_model_ratio))

    def texture_scale_for(self, semantic: str) -> float:
        return float(self.texture_scales.get(semantic,
                                             self.default_texture_scale))


_PROFILES = {
    "safe": FallbackProfile(
        name="safe",
        description=("Conservative static-mesh QEM and semantic texture "
                     "resize. Skinned, alpha, text/sign and unknown-collision "
                     "assets are preserved."),
        model_ratios={
            "static_prop": 0.70,
            "clutter": 0.72,
            "building": 0.68,
            "interior": 0.70,
            "weapon": 0.78,
            "foliage": 0.80,
        },
        default_model_ratio=0.70,
        texture_scales={
            "diffuse": 0.75,
            "environment": 0.75,
            "foliage": 0.75,
            "normal": 1.0,
            "specular": 0.50,
            "gloss": 0.50,
            "glow": 0.75,
            "alpha_mask": 1.0,
            "sign_text": 1.0,
            "ui": 1.0,
        },
        default_texture_scale=0.75,
        texture_limits={
            "max_pixel_error": 0.03,
            "max_alpha_error": 0.005,
            "max_normal_error": 0.06,
            "min_ssim": 0.92,
            "max_vram_increase": 0,
        },
    ),
    "balanced": FallbackProfile(
        name="balanced",
        description=("Stronger geometry reduction. Alpha-test assets may be "
                     "processed but review is recommended."),
        model_ratios={
            "static_prop": 0.50,
            "clutter": 0.52,
            "building": 0.48,
            "interior": 0.50,
            "weapon": 0.62,
            "foliage": 0.65,
        },
        default_model_ratio=0.50,
        texture_scales={
            "diffuse": 0.50,
            "environment": 0.50,
            "foliage": 0.50,
            "normal": 0.75,
            "specular": 0.50,
            "gloss": 0.50,
            "glow": 0.50,
            "alpha_mask": 1.0,
            "sign_text": 1.0,
            "ui": 1.0,
        },
        default_texture_scale=0.50,
        allow_alpha_test=True,
        require_review=True,
        texture_limits={
            "max_pixel_error": 0.04,
            "max_alpha_error": 0.01,
            "max_normal_error": 0.08,
            "min_ssim": 0.85,
            "max_vram_increase": 0,
        },
    ),
    "aggressive": FallbackProfile(
        name="aggressive",
        description=("Explicit opt-in only. Stronger reduction, alpha blend "
                     "assets allowed, every result is marked for review."),
        model_ratios={
            "static_prop": 0.35,
            "clutter": 0.38,
            "building": 0.32,
            "interior": 0.35,
            "weapon": 0.50,
            "foliage": 0.50,
        },
        default_model_ratio=0.35,
        texture_scales={
            "diffuse": 0.25,
            "environment": 0.25,
            "foliage": 0.25,
            "normal": 0.50,
            "specular": 0.25,
            "gloss": 0.25,
            "glow": 0.25,
            "alpha_mask": 0.50,
            "sign_text": 1.0,
            "ui": 1.0,
        },
        default_texture_scale=0.25,
        allow_alpha_test=True,
        allow_alpha_blend=True,
        require_review=True,
        texture_limits={
            "max_pixel_error": 0.06,
            "max_alpha_error": 0.02,
            "max_normal_error": 0.12,
            "min_ssim": 0.75,
            "max_vram_increase": 0,
        },
    ),
}


def list_profiles() -> list[str]:
    return sorted(_PROFILES)


def get_profile(name: str) -> FallbackProfile:
    try:
        return _PROFILES[name]
    except KeyError as exc:
        raise ValueError(
            f"unknown fallback profile {name!r}; expected one of "
            + ", ".join(list_profiles())) from exc


def profile_dict(name: str) -> dict:
    profile = get_profile(name)
    return {
        "name": profile.name,
        "description": profile.description,
        "model_ratios": dict(profile.model_ratios),
        "default_model_ratio": profile.default_model_ratio,
        "texture_scales": dict(profile.texture_scales),
        "default_texture_scale": profile.default_texture_scale,
        "min_triangles": profile.min_triangles,
        "min_texture_side": profile.min_texture_side,
        "allow_skinned": profile.allow_skinned,
        "allow_unsupported_shaders": profile.allow_unsupported_shaders,
        "allow_alpha_test": profile.allow_alpha_test,
        "allow_alpha_blend": profile.allow_alpha_blend,
        "allow_sign_textures": profile.allow_sign_textures,
        "allow_unknown_collision": profile.allow_unknown_collision,
        "require_review": profile.require_review,
        "texture_limits": dict(profile.texture_limits),
    }
