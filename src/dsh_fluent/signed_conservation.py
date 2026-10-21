# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Definition-bound signed balances for future case-specific Gate admission.

Legacy absolute-value gates are unchanged. This opt-in ledger must be bound to
the complete reviewed boundary/source list before it can qualify a real Case.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SignedConservationLedger:
    unit: str
    # Outward boundary flux is positive; entering flux stays negative.
    # A positive volumetric heat source has coefficient -1 in the energy sum.
    coefficients: dict[str, int]
    expected_terms: frozenset[str]
    epsilon: float

    def evaluate(self, reports):
        if (set(self.coefficients) != self.expected_terms or not self.expected_terms
                or any(type(c) is not int or c not in {-1, 1} for c in self.coefficients.values())
                or self.unit not in {'kg/s', 'W'} or isinstance(self.epsilon, bool)
                or not math.isfinite(self.epsilon) or self.epsilon <= 0):
            raise ValueError('Balance requires a complete approved signed term ledger and units')
        terms = {}
        for name, coefficient in self.coefficients.items():
            raw = reports.get(name, {})
            value = raw.get('value')
            if (raw.get('unit') != self.unit or isinstance(value, bool)
                    or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError('Missing/nonfinite balance term or incompatible unit: ' + name)
            terms[name] = coefficient * value
        incoming = -sum(v for v in terms.values() if v < 0)
        outgoing = sum(v for v in terms.values() if v >= 0)
        residual = sum(terms.values())
        if not all(math.isfinite(v) for v in (incoming, outgoing, residual)):
            raise ValueError('Nonfinite aggregate conservation balance')
        return {'signed_terms': terms, 'signed_residual': residual, 'unit': self.unit,
                'relative_error': abs(residual) / max(incoming, outgoing, self.epsilon)}
