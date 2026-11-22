"""Workout arithmetic and consistency checks, independent from model-generated totals."""
import re
import unicodedata

from coach_service import CoachError

LEGACY_BLOCK = {'label', 'seconds', 'repeat', 'recovery_seconds', 'target', 'recovery_target'}
V2_BLOCK = {'phase', 'label', 'duration_seconds', 'distance_meters', 'repetitions', 'recovery_seconds', 'target', 'recovery_target'}
FRACTION = re.compile(r'(\d+)\s*(?:[x×*]|fois)\s*(\d+(?:[.,]\d+)?)\s*(minutes?|min|[\u2032\u2019\u0027]|km|m\b|secondes?|sec|s\b)(?:\s*(\d{1,2})\s*(?:s|sec|["”]))?', re.I)
SINGLE_TIME = re.compile(r'(\d+(?:[.,]\d+)?)\s*(minutes?|min|[\u2032\u2019\u0027])(?![a-z])(?:\s*(\d{1,2})\s*(?:s|sec|["”]))?', re.I)
PACE_TARGET = re.compile(r'(\d{1,2}):([0-5]\d)(?:\s*[-–—à]\s*(\d{1,2}):([0-5]\d))?\s*(?:min\s*)?/\s*km', re.I)


def bounded_int(value, minimum, maximum, name):
    if type(value) is not int or not minimum <= value <= maximum:
        raise CoachError(f'{name} invalide.', 400)
    return value


def clean_text(value, maximum, name, empty=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or (not empty and not value.strip()):
        raise CoachError(f'{name} invalide.', 400)
    return value.strip()


def phase_for(label):
    label = ''.join(c for c in unicodedata.normalize('NFD', label.lower()) if not unicodedata.combining(c))
    return 'warmup' if 'echauff' in label else 'cooldown' if 'retour au calme' in label else 'work'


def normalize_block(block):
    if not isinstance(block, dict):
        raise CoachError('Bloc invalide.', 400)
    if set(block) == V2_BLOCK:
        seconds, distance, repeat, phase = block['duration_seconds'], block['distance_meters'], block['repetitions'], block['phase']
    elif set(block) == LEGACY_BLOCK or set(block) == LEGACY_BLOCK | {'distance_m', 'phase'}:
        seconds, distance, repeat = block['seconds'], block.get('distance_m'), block['repeat']
        phase = block.get('phase', phase_for(block['label']))
    else:
        raise CoachError('Champs de bloc invalides.', 400)
    if phase not in ('warmup', 'work', 'recovery', 'cooldown', 'other'):
        raise CoachError('Phase de séance invalide.', 400)
    if (seconds is None) == (distance is None):
        raise CoachError('Un bloc doit avoir une durée OU une distance, jamais les deux.', 400)
    if seconds is not None:
        bounded_int(seconds, 1, 14400, 'Durée d’une répétition')
    if distance is not None:
        bounded_int(distance, 10, 100000, 'Distance d’une répétition')
    bounded_int(repeat, 1, 30, 'Nombre de répétitions')
    recovery = bounded_int(block['recovery_seconds'], 0, 3600, 'Récupération')
    if repeat == 1 and recovery:
        raise CoachError('Un bloc sans répétition ne comporte pas de récupération entre répétitions.', 400)
    if phase in ('warmup', 'cooldown') and repeat != 1:
        raise CoachError('Échauffement et retour au calme doivent avoir une seule répétition.', 400)
    return {'phase': phase, 'label': clean_text(block['label'], 120, 'Libellé'), 'seconds': seconds,
        'distance_m': distance, 'repeat': repeat, 'recovery_seconds': recovery,
        'target': clean_text(block['target'], 180, 'Cible', True) or 'Sans cible chiffrée',
        'recovery_target': clean_text(block['recovery_target'], 180, 'Récupération', True)}


def quantity(match):
    amount, unit = float(match.group(2).replace(',', '.')), match.group(3).lower()
    if unit == 'km':
        return None, round(amount * 1000)
    if unit == 'm':
        return None, round(amount)
    return round(amount * (60 if unit.startswith('min') or unit in ("'", '’', '′') else 1)) + int(match.group(4) or 0), None


def consistency_issues(session):
    blocks = session['blocks']
    issues = []
    for text in [session['title'], session.get('notes', '')] + [b['label'] for b in blocks]:
        for match in FRACTION.finditer(text):
            seconds, distance = quantity(match)
            if not any(b['repeat'] == int(match.group(1)) and b['seconds'] == seconds and b.get('distance_m') == distance for b in blocks):
                issues.append(f'« {match.group(0)} » ne correspond à aucun bloc : vérifiez le nombre de répétitions et leur durée ou distance.')
    # A single time in the session title denotes its total, never just one work block.
    if not FRACTION.search(session['title']) and session['total_seconds'] is not None:
        for match in SINGLE_TIME.finditer(session['title']):
            announced = round(float(match.group(1).replace(',', '.')) * 60) + int(match.group(3) or 0)
            if announced != session['total_seconds']:
                issues.append(f'Le titre annonce {match.group(1)} min ; les blocs totalisent {session["total_seconds"]/60:g} min.')
    for b in blocks:
        for match in FRACTION.finditer(b['target']):
            seconds, distance = quantity(match)
            if (int(match.group(1)), seconds, distance) != (b['repeat'], b['seconds'], b.get('distance_m')):
                issues.append('La cible contient des répétitions différentes de celles du bloc.')
        if re.search(r'(?:allure\s+)?seuil\s+(?:10\s*km|AS\s*10)', b['target'], re.I):
            issues.append('La cible confond seuil et allure spécifique 10 km : elle doit être précisée.')
    return list(dict.fromkeys(issues))


def pace_range(target):
    # Estimates are derived only from explicit min:sec/km values, never from an effort label.
    if not re.search(r'/\s*km|min\s*/\s*km', target, re.I):
        return None
    values = [int(m) * 60 + int(s) for m, s in re.findall(r'(\d{1,2})[:\u0027\u2019\u2032](\d{2})', target) if int(s) < 60]
    values = [v for v in values if 120 <= v <= 1200]
    return (min(values), max(values)) if values else None


def explicit_pace_target(target):
    """Require one standalone pace or range the Garmin converter can encode."""
    match = PACE_TARGET.fullmatch(target.strip())
    if not match:
        return False
    bounds = [(match[1], match[2])]
    if match[3] is not None:
        bounds.append((match[3], match[4]))
    return all(120 <= int(minutes) * 60 + int(seconds) <= 1200 for minutes, seconds in bounds)


def running_pace_issues(session):
    """Return locations of missing or invalid watch pace targets on a normalized session."""
    if session['sport'] != 'running':
        return []
    issues = []
    for index, block in enumerate(session['blocks']):
        label = block['label']
        if not explicit_pace_target(block['target']):
            issues.append({'path': f'blocks[{index}].target', 'error': f'{label} : renseigner une allure ou une plage en min/km.'})
        if block['repeat'] > 1 and block['recovery_seconds'] and not explicit_pace_target(block['recovery_target']):
            issues.append({'path': f'blocks[{index}].recovery_target',
                           'error': f'Récupération entre les fractions de « {label} » : renseigner une allure ou une plage en min/km.'})
    return issues


def workout_metrics(blocks):
    known_seconds = sum((b['seconds'] or 0) * b['repeat'] + b['recovery_seconds'] * (b['repeat'] - 1) for b in blocks)
    known_distance = sum((b.get('distance_m') or 0) * b['repeat'] for b in blocks)
    complete = all(b['seconds'] is not None for b in blocks)
    estimated_min = estimated_max = known_seconds
    estimate_possible = True
    for b in blocks:
        if b.get('distance_m') is not None:
            pace = pace_range(b['target'])
            if not pace:
                estimate_possible = False
            else:
                estimated_min += b['distance_m'] * b['repeat'] / 1000 * pace[0]
                estimated_max += b['distance_m'] * b['repeat'] / 1000 * pace[1]
    return {'total_seconds': known_seconds if complete else None, 'known_seconds': known_seconds,
        'known_distance_m': known_distance, 'estimated_seconds_min': round(estimated_min) if estimate_possible and not complete else None,
        'estimated_seconds_max': round(estimated_max) if estimate_possible and not complete else None}


def normalize_session(value, strict=True):
    required = {'date', 'title', 'sport', 'category', 'notes', 'blocks'}
    if not isinstance(value, dict) or not required <= set(value):
        raise CoachError('Séance proposée invalide.', 400)
    if not isinstance(value['blocks'], list) or not 1 <= len(value['blocks']) <= 12:
        raise CoachError('Une séance doit comporter de 1 à 12 blocs.', 400)
    blocks = [normalize_block(b) for b in value['blocks']]
    metrics = workout_metrics(blocks)
    if metrics['known_seconds'] > 21600 or (metrics['estimated_seconds_max'] or 0) > 21600:
        raise CoachError('La durée calculée d’une séance dépasse six heures.', 400)
    result = {'date': value['date'], 'title': clean_text(value['title'], 120, 'Titre'), 'sport': value['sport'],
        'category': value['category'], 'notes': clean_text(value['notes'], 1600, 'Consignes', True),
        'purpose': clean_text(value.get('purpose', ''), 2000, 'Objectif de séance', True), 'blocks': blocks, **metrics}
    if 'time_slot' in value:
        if value['time_slot'] not in ('unspecified', 'morning', 'midday', 'evening'):
            raise CoachError('Créneau de séance invalide.', 400)
        result['time_slot'] = value['time_slot']
    issues = consistency_issues(result)
    if strict and issues:
        raise CoachError('Séance incohérente : ' + ' '.join(issues), 400)
    result['integrity'] = {'valid': not issues, 'issues': issues}
    return result


def session_input(value):
    return {k: value[k] for k in ('date', 'title', 'sport', 'category', 'notes', 'purpose', 'blocks', 'time_slot') if k in value}
