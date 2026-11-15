"""Bounded, GPS-free summaries. Never interpolate gaps or infer physiological thresholds."""
import statistics
from athlete_context import number

# Explicit channel selection: no coordinates, timestamps, FIT or device identity.
CHANNELS = {
    'directHeartRate': ('hr_bpm', True),
    'directSpeed': ('speed_mps', False),
    'directElevation': ('altitude_m', False),
    'directAirTemperature': ('sensor_temperature_c', False),
    'directPower': ('power_w', False),
    'directRunCadence': ('cadence_spm', False),
    'directGradeAdjustedSpeed': ('grade_adjusted_speed_mps', False),
    'directGroundContactTime': ('ground_contact_ms', True),
    'directStrideLength': ('stride_length_cm', True),
}
MAX_WINDOWS = 360


def minute_windows(records):
    groups = {}
    previous = None
    steps = []
    rejected = 0
    overflow = 0
    for record in records:
        t = number(record.get('sumDuration'))
        if t is None or t < 0 or previous is not None and t <= previous:
            rejected += 1
            continue
        if previous is not None:
            steps.append(t - previous)
        previous = t
        index = int(t // 60)
        if index >= MAX_WINDOWS:
            overflow += 1
            continue
        groups.setdefault(index, []).append((t, record))
    windows = []
    for index, rows in sorted(groups.items()):
        item = {'start_s': index * 60, 'end_s_exclusive': (index + 1) * 60,
                'sample_count': len(rows), 'first_observed_s': rows[0][0], 'last_observed_s': rows[-1][0]}
        for key, (label, positive) in CHANNELS.items():
            pairs = [(t, number(r.get(key))) for t, r in rows]
            pairs = [(t, v) for t, v in pairs if v is not None and (v > 0 if positive else key in ('directElevation', 'directAirTemperature') or v >= 0)]
            values = [v for _, v in pairs]
            if not values:
                continue
            item[label] = {'valid_samples': len(values),
                           'median': round(statistics.median(values), 3) if values else None,
                           'min': min(values) if values else None, 'max': max(values) if values else None}
            if key == 'directHeartRate':
                first = [v for t, v in pairs if t < index * 60 + 15]
                last = [v for t, v in pairs if t >= index * 60 + 45]
                item[label].update(first_15s_median=statistics.median(first) if first else None,
                                   last_15s_median=statistics.median(last) if last else None)
        windows.append(item)
    return {'window_seconds': 60, 'time_basis': 'sumDuration: durée chronométrée Garmin, pas horloge civile',
            'windows': windows, 'window_limit': MAX_WINDOWS, 'omitted_samples_after_limit': overflow,
            'rejected_time_samples': rejected,
            'positive_step_s': {'median': statistics.median(steps) if steps else None,
                                'max': max(steps) if steps else None,
                                'gaps_over_5s': sum(s > 5 for s in steps)},
            'method': 'Fenêtres [début, fin[ ; statistiques des échantillons non pondérées dans le temps. '
                      'Zéros de vitesse/puissance/cadence conservés. Aucune interpolation. '
                      'Une fenêtre absente est inconnue ; la dernière peut être partielle. '
                      'Altitude min/max décrit le relief, pas un D+ cumulé. '
                      'Température du capteur, pas une mesure météo certifiée. '
                      'Aucune dérive cardiaque corrigée ni mesure de récupération validée.'}



def channel_summary(records):
    """Whole-activity summaries for compact weekly evidence, with explicit counts."""
    result = {}
    for key, (label, positive) in CHANNELS.items():
        values = [number(r.get(key)) for r in records]
        values = [v for v in values if v is not None and
                  (v > 0 if positive else key in ('directElevation', 'directAirTemperature') or v >= 0)]
        if values:
            result[label] = {'valid_samples':len(values), 'median':round(statistics.median(values),3),
                             'min':min(values), 'max':max(values)}
    return {'channels':result, 'method':'Statistiques des échantillons examinés, non pondérées dans le temps ; température du capteur distincte de la météo. Altitude min/max ne donne pas le D+.'}


def environmental_context(name, raw):
    if name == 'hr_zones':
        zones = []
        for row in raw[:10] if isinstance(raw, list) else []:
            if not isinstance(row, dict):
                continue
            zone, seconds, low = (number(row.get(k)) for k in ('zoneNumber', 'secsInZone', 'zoneLowBoundary'))
            if zone is None or not 1 <= zone <= 5 or seconds is None or seconds < 0:
                continue
            zones.append({'zone': zone, 'duration_s': seconds, 'lower_boundary_bpm': low})
        return {'zones': zones, 'source': 'Répartition fournie par Garmin pour cette activité',
                'limits': 'Bornes de cette activité ; peuvent différer du profil actuel. '
                          'Zones non assimilées à des seuils physiologiques. Aucune durée inventée pour les zones absentes.'}
    # Garmin weather values lack an explicit unit in some responses. Do not guess it.
    fields = ('temp', 'apparentTemp', 'relativeHumidity', 'windSpeed', 'windGust', 'windDirection')
    return {'values': {k: number(raw.get(k)) for k in fields} if isinstance(raw, dict) else {},
            'source': 'Météo associée par Garmin, distincte du capteur de la montre',
            'units': 'Valeurs Garmin brutes ; unités non confirmées, ne pas convertir ni interpréter quantitativement température/vent.',
            'limits': 'Observation météo associée, pas une série sur tout le parcours ; valeurs nulles = inconnues.'}
