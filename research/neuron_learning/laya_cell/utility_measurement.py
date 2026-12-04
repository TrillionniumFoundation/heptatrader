"""Bind dimensionless prediction loss to its measured loss sequence and time order.

This is a training diagnostic, not realized profit or a global NDU optimizer.
The native bridge remains responsible for Q32 recursion and its receipt.
"""
from __future__ import annotations

import math
import re

from .integrity import ContractError, digest

BRIER_PROFILE = 'NEGATIVE_MEAN_MULTICLASS_BRIER_V1'
_SHA = re.compile(r'^[0-9a-f]{64}$')


def brier_request(losses, rows, dataset_id, objective_id, *,
                  output_profile='RAW_PRICE_SOFTMAX'):
    if not losses or len(losses) != len(rows) or len(rows) > 512:
        raise ContractError('NDU_OBSERVATION_BOUND')
    if (not isinstance(output_profile, str) or not output_profile
            or len(output_profile) > 256):
        raise ContractError('NDU_OUTPUT_PROFILE')
    observations = []
    for loss, row in zip(losses, rows):
        if type(loss) not in (int, float) or not math.isfinite(loss) or not 0 <= loss <= 2.00001:
            raise ContractError('NDU_BRIER_UNITS_INVALID')
        anchor = row.get('anchor_ms')
        receipt = row.get('outcome_receipt_digest')
        if type(anchor) is not int or not 0 <= anchor <= 20_000_000_000_000:
            raise ContractError('NDU_ANCHOR_INVALID')
        if not isinstance(receipt, str) or not _SHA.fullmatch(receipt) or receipt == '0' * 64:
            raise ContractError('NDU_OUTCOME_RECEIPT_INVALID')
        observations.append({'anchor_ms': anchor, 'outcome_receipt_digest': receipt,
                             'brier': float(loss)})
    observations.sort(key=lambda item: (item['anchor_ms'], item['outcome_receipt_digest']))
    identities = [item['outcome_receipt_digest'] for item in observations]
    if len(set(identities)) != len(identities):
        raise ContractError('NDU_DUPLICATE_OBSERVATION')
    measurement = {
        'schema': 'heptatrader.brier-utility-measurement.v1',
        'output_profile': output_profile,
        'utility_profile': BRIER_PROFILE,
        'event_order': 'ANCHOR_MS_THEN_OUTCOME_RECEIPT_DIGEST',
        'discount_timescale_ms': 3_600_000,
        'aggregation': 'MEAN_THEN_EVENT_DISCOUNT',
        'observations': observations,
        'training_only': True,
        'realized_profit_claimed': False,
    }
    events = []
    for i, observation in enumerate(observations):
        dt = (observations[i + 1]['anchor_ms'] - observation['anchor_ms']
              if i + 1 < len(observations) else 0)
        events.append({'instant': -observation['brier'] / len(observations),
                       'discount': math.exp(-dt / 3_600_000),
                       'event_digest': observation['outcome_receipt_digest']})
    request = {'op': 'typed_utility', 'utility_profile': BRIER_PROFILE,
               'measurement_digest': digest(measurement), 'events': events,
               'dataset_digest': dataset_id, 'objective_digest': objective_id,
               'outcome_digest': digest([item['outcome_receipt_digest'] for item in observations])}
    return request, measurement
