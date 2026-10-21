# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Reusable, deterministic providers selected by physical facts, never case names."""
from __future__ import annotations

from .physics import PhysicsFeatureExtractor, _read, _observation
from .schema import PhysicsFeatures


class GenericFeatureRegistry:
    VERSION = 'generic-features-v1'
    PROVIDERS = {
        'geometry': {'triggers': [], 'features': ['characteristic_length', 'heat_transfer_area']},
        'flow': {'triggers': ['fluid', 'flow', 'velocity', 'pressure'], 'features': ['velocity_scale', 'reynolds_number', 'mass_flow']},
        'thermal': {'triggers': ['energy', 'thermal', 'heat'], 'features': ['thermal_load', 'heat_flux', 'prandtl_number', 'peclet_number']},
        'mass_transfer': {'triggers': ['species', 'diffusion', 'mass_transfer'], 'features': ['schmidt_number']},
        'turbulence': {'triggers': ['turbulence', 'viscous'], 'features': ['turbulence_intensity']},
        'multiphase': {'triggers': ['multiphase', 'vof', 'dpm', 'mixture'], 'features': ['phase_fraction']},
        'combustion': {'triggers': ['combustion', 'reaction', 'fgm', 'flame'], 'features': ['equivalence_ratio']},
    }

    def selected(self, profile):
        def enabled(value):
            if isinstance(value, dict):
                return any(enabled(v) for v in value.values())
            if isinstance(value, list):
                return any(enabled(v) for v in value)
            return value not in (False, None, '', 'none', 'off', 'disabled')
        active = [str(k).lower() for k, v in profile.physical_models.items()
                  if enabled(v)]
        active += [str(p.get('rule_id', '')).lower() for p in profile.parameters]
        active += [key.lower() for key, value in profile.readbacks.items() if value.value is not None]
        if profile.fluid_zones:
            active.append('fluid')
        return [name for name, provider in self.PROVIDERS.items()
                if name == 'geometry' or any(t in key for t in provider['triggers'] for key in active)]

    def extract(self, profile):
        # An agent estimate remains an estimate even if its caller labels it verified.
        profile = profile.model_copy(deep=True)
        for observation in profile.readbacks.values():
            if observation.knowledge_kind in ('PHYSICS_ESTIMATE', 'ASSUMPTION'):
                observation.verification = 'UNVERIFIED'
        # Preserve the existing reviewed derivations (including domain plugins).
        features = PhysicsFeatureExtractor().extract(profile).features
        selected = self.selected(profile)
        if 'geometry' in selected:
            value, ref = _read(profile, 'heat_transfer_area_m2', None, 'm²')
            features['heat_transfer_area'] = _observation(value, 'm²', [ref], ['verified heat transfer area'])
        if 'mass_transfer' in selected:
            rho, r = _read(profile, 'density_kg_m3', 'density', 'kg/m³')
            mu, m = _read(profile, 'dynamic_viscosity_Pa_s', 'viscosity', 'Pa·s')
            diffusion, d = _read(profile, 'mass_diffusivity_m2_s', None, 'm²/s')
            facts = [profile.readbacks.get(k) for k in ('density_kg_m3', 'dynamic_viscosity_Pa_s', 'mass_diffusivity_m2_s')]
            objects = {f.object_id for f in facts if f and f.object_id}
            consistent = len(objects) <= 1
            value = mu / (rho * diffusion) if consistent and None not in (rho, mu, diffusion) else None
            features['schmidt_number'] = _observation(value, 'dimensionless', [r, m, d],
                ['verified density, viscosity and mass diffusivity for one fluid / state'])
        for family, key, unit in (('turbulence', 'turbulence_intensity', 'dimensionless'),
                                  ('multiphase', 'phase_fraction', 'dimensionless'),
                                  ('combustion', 'equivalence_ratio', 'dimensionless')):
            if family not in selected:
                continue
            value, ref = _read(profile, key, None, unit)
            zero = profile.readbacks.get(key)
            if (key in ('phase_fraction', 'turbulence_intensity') and zero and zero.value == 0
                    and not isinstance(zero.value, bool) and zero.unit == unit and zero.source
                    and zero.verification == 'VERIFIED' and zero.profile_version == profile.profile_version):
                from .schema import EvidenceRef
                value = 0.0
                ref = EvidenceRef(source_type='model_readback', source_id=key, fact=f'{key}=0.0 {unit}',
                                  profile_version=profile.profile_version, verification='VERIFIED')
            if key in ('phase_fraction', 'turbulence_intensity') and value is not None and value > 1:
                value, ref = None, None
            features[key] = _observation(value, unit, [ref], [f'verified {key}; no default supplied'])
        return PhysicsFeatures(profile_version=profile.profile_version, features=features)

    def contract(self):
        return {'version': self.VERSION, 'providers': self.PROVIDERS,
                'missing_fact_policy': 'UNKNOWN', 'default_physical_values': False,
                'selection': 'physical models, boundary/parameter metadata and available facts',
                'core': 'PhysicsFeatureExtractor'}
