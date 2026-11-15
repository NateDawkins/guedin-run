"""Race portfolio, partial dates and a current focus, independent of weekly plans."""
import calendar
import math
import uuid
from datetime import date

from coach_service import CoachError

LEGACY_FIELDS = ('name', 'date', 'distance', 'elevation', 'terrain', 'time')
FIELDS = {*LEGACY_FIELDS, 'month', 'format', 'priority', 'target', 'notes'}
FORMATS = {'road', 'trail', 'backyard', 'other'}
PRIORITIES = {'A', 'B', 'C'}
EMPTY_GOAL = {key: '' for key in LEGACY_FIELDS}


def migrate_goals(current):
    """Wrap the existing goal once, preserving its values and a stable identity."""
    if 'goals' in current:
        return False
    old = current.get('goal') or {}
    goals = []
    if any(old.get(key) for key in LEGACY_FIELDS):
        goals.append({**EMPTY_GOAL, **{k: old.get(k, '') for k in LEGACY_FIELDS},
                      'id': str(uuid.uuid4()), 'month': '', 'format': 'other',
                      'priority': 'A', 'target': '', 'notes': '', 'status': 'active'})
    current['goals'] = goals
    current['focus_goal_id'] = goals[0]['id'] if goals else None
    return True


def date_bounds(goal):
    """A known month is an interval, never an invented race day."""
    try:
        if goal.get('date'):
            day = date.fromisoformat(goal['date'])
            return day, day
        if goal.get('month'):
            year, month = map(int, goal['month'].split('-'))
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    except (TypeError, ValueError):
        pass
    return None, None


def goal_view(current, as_of):
    decorated = []
    for original in current.get('goals', []):
        start, end = date_bounds(original)
        decorated.append({**original, 'date_precision': 'day' if original.get('date') else 'month' if original.get('month') else 'unknown',
                          'timing': 'past' if end and end < as_of else 'upcoming' if start else 'undated'})
    active = [g for g in decorated if g.get('status') != 'archived']
    eligible = [g for g in active if g['timing'] != 'past']
    order = lambda g: (date_bounds(g)[0] or date.max, g.get('priority', 'B'), g['id'])
    eligible.sort(key=order)
    explicit = next((g for g in eligible if g['id'] == current.get('focus_goal_id')), None)
    focus = explicit or next(iter(eligible), None)
    if not focus and active:
        focus = max(active, key=lambda g: date_bounds(g)[1] or date.min)
    decorated.sort(key=lambda g: (g.get('status') == 'archived', g['timing'] == 'past', *order(g)))
    return {'goals': decorated, 'goal': focus or dict(EMPTY_GOAL),
            'focus_goal_id': current.get('focus_goal_id'),
            'goal_focus': {'id': focus['id'] if focus else None, 'mode': 'manual' if explicit else 'automatic',
                           'rule': 'Cap choisi par l’utilisateur, sinon prochaine course active datée ; une date passée reste un historique.'}}


def validate_goal(values, previous=None):
    if not isinstance(values, dict) or set(values) - FIELDS:
        raise CoachError('Champ d’objectif inconnu.', 400)
    for key, value in values.items():
        maximum = 500 if key == 'notes' else 300 if key == 'target' else 150
        if not isinstance(value, str) or len(value) > maximum:
            raise CoachError('Champ d’objectif invalide ou trop long.', 400)
    merged = {**EMPTY_GOAL, 'month': '', 'format': 'other', 'priority': 'B', 'target': '', 'notes': '',
              **(previous or {}), **{key: value.strip() for key, value in values.items()}}
    if not merged['name']:
        raise CoachError('Donnez un nom à la course.', 400)
    if merged['format'] not in FORMATS or merged['priority'] not in PRIORITIES:
        raise CoachError('Format ou priorité de course invalide.', 400)
    if merged['date'] and merged['month']:
        raise CoachError('Choisissez une date exacte ou un mois, pas les deux.', 400)
    if merged['date']:
        try:
            day = date.fromisoformat(merged['date'])
            if day.isoformat() != merged['date']:
                raise ValueError()
        except ValueError:
            raise CoachError('Date de course invalide.', 400) from None
    if merged['month']:
        try:
            year, month = map(int, merged['month'].split('-'))
            first = date(year, month, 1)
            if f'{first.year:04d}-{first.month:02d}' != merged['month']:
                raise ValueError()
        except ValueError:
            raise CoachError('Mois de course invalide.', 400) from None
    for key, low, high in [('distance', .1, 1000), ('elevation', 0, 100000)]:
        if merged[key]:
            try:
                value = float(merged[key].replace(',', '.'))
                if not math.isfinite(value) or not low <= value <= high:
                    raise ValueError()
            except ValueError:
                raise CoachError('Distance ou dénivelé hors limites.', 400) from None
            merged[key] = merged[key].replace(',', '.')
    return merged


def apply_goal_change(current, data, as_of):
    action, identifier = data.get('action'), data.get('id')
    if action not in ('save', 'archive', 'restore', 'focus'):
        raise CoachError('Action sur les objectifs invalide.', 400)
    if identifier is not None and (not isinstance(identifier, str) or not identifier):
        raise CoachError('Identifiant d’objectif invalide.', 400)
    goals = current['goals']
    item = next((g for g in goals if g['id'] == identifier), None) if identifier else None
    if identifier and not item:
        raise CoachError('Objectif introuvable. Rechargez la liste.', 404)
    if action == 'focus':
        if item and (item.get('status') == 'archived' or (date_bounds(item)[1] and date_bounds(item)[1] < as_of)):
            raise CoachError('Choisissez une course à venir pour le cap du moment.', 400)
        current['focus_goal_id'] = identifier
    elif action == 'save':
        value = validate_goal(data.get('values'), item)
        if item:
            item.update(value)
        else:
            if len(goals) >= 100 or sum(g.get('status') != 'archived' for g in goals) >= 30:
                raise CoachError('Limite de 30 objectifs actifs et 100 conservés. Archivez une course avant d’en ajouter.', 400)
            goals.append({**value, 'id': str(uuid.uuid4()), 'status': 'active'})
    else:
        if not item:
            raise CoachError('Choisissez un objectif.', 400)
        if action == 'restore' and item.get('status') == 'archived' and sum(g.get('status') != 'archived' for g in goals) >= 30:
            raise CoachError('Limite de 30 objectifs actifs atteinte.', 400)
        item['status'] = 'archived' if action == 'archive' else 'active'
        if action == 'archive' and current.get('focus_goal_id') == identifier:
            current['focus_goal_id'] = None
    # Keep the legacy field coherent for older code paths and stored snapshots.
    current['goal'] = {k: v for k, v in goal_view(current, as_of)['goal'].items() if k not in ('timing', 'date_precision')}
