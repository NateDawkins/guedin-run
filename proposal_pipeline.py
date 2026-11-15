"""Prepare model proposals without trusting redundant display totals or altering workouts."""
import copy
import re
from datetime import date,timedelta

from coach_service import CoachError
from workout_contract import FRACTION, SINGLE_TIME, normalize_session
from planning_constraints import effective_sport


def duration_label(seconds):
    minutes, remainder = divmod(seconds, 60)
    return f'{minutes} min' + (f' {remainder} s' if remainder else '') if minutes else f'{remainder} s'


def fraction_label(block):
    if block['distance_m'] is not None:
        meters = block['distance_m']
        unit = f'{meters/1000:g} km' if meters >= 1000 else f'{meters} m'
    else:
        unit = duration_label(block['seconds'])
    return f'{block["repeat"]} × {unit}'


def canonical_week_summary(sessions, adjustments=()):
    running=sum(s.get('sport')=='running' for s in sessions)
    others=len(sessions)-running
    summary=f'{running} sortie'+('s' if running!=1 else '')+' de course'
    if others:
        summary+=f' et {others} séance'+('s' if others!=1 else '')+' dans les autres sports'
    summary+=' proposées. Les dates, contenus et durées sont présentés dans le tableau.'
    if adjustments:
        summary+=' Les vérifications et changements sont détaillés avant votre décision.'
    return summary


def explicit_duration_request(messages, seconds):
    """Conservative protection: never resolve an explicit user's time request by relabeling it."""
    for message in messages:
        if message.get('role') != 'user':
            continue
        text = message.get('content', '')
        patterns = (r'(\d+)\s*(?:min(?:utes?)?|[′’\'])\s*(?:au total|maximum|max\b|en tout|tout compris)',
                    r'(?:footing|sortie|séance|EF)\s+(?:de\s+)?(\d+)\s*(?:min(?:utes?)?|[′’\'])')
        if any(int(m.group(1))*60 == seconds for pattern in patterns for m in re.finditer(pattern, text, re.I)):
            return True
    return False


def prepare_model_proposal(payload, messages=(), constraints=None):
    """Names are presentation only. Canonical durations always come from unchanged blocks.

    A conflicting fraction/count is never repaired here. Only redundant time labels
    may be removed, with an explicit review note, and never against a detected user budget.
    """
    value = copy.deepcopy(payload)
    adjustments = []
    if not isinstance(value, dict) or not isinstance(value.get('sessions'), list):
        return value, adjustments
    constraints = constraints or {}
    sessions = []
    for index, session in enumerate(value['sessions']):
        if not isinstance(session, dict):
            sessions.append(session)
            continue
        raw_name = session.get('name', session.get('title', ''))
        if session.get('sport') == 'other' and session.get('blocks') == [] and isinstance(raw_name, str) and re.search(r'^\s*(?:repos\b|jour sans\b|journée sans\b)', raw_name, re.I):
            adjustments.append({'path':f'sessions[{index}]','date':session.get('date'),'original':raw_name,
                'kind':'rest_placeholder_removed','message':f'« {raw_name} » : entrée sans entraînement retirée de la liste des séances. Aucun bloc d’activité n’a été modifié.'})
            continue
        sport = effective_sport(session)
        try:
            day = date.fromisoformat(session.get('date',''))
        except (TypeError,ValueError):
            sessions.append(session)
            continue
        if sport == 'running' and day.weekday() in constraints.get('blocked_running_weekdays',[]):
            adjustments.append({'path':f'sessions[{index}]','date':session['date'],'original':raw_name,'kind':'excluded_running_day',
                'message':f'« {raw_name} » retiré : vous avez explicitement exclu la course ce jour-là. Les blocs des séances conservées sont inchangés.'})
            continue
        if sport != session.get('sport'):
            session['sport'] = sport
            adjustments.append({'path':f'sessions[{index}].sport','date':session['date'],'original':raw_name,'kind':'sport_classification',
                'message':f'« {raw_name} » classé selon son contenu réel ; les quantités des blocs restent inchangées.'})
        reserved = constraints.get('reserved_sport_weekdays',{}).get(sport)
        if reserved is not None and day.weekday() != reserved:
            scheduled=(date.fromisoformat(value['week_start'])+timedelta(days=reserved)).isoformat()
            adjustments.append({'path':f'sessions[{index}].date','date':scheduled,'original':session['date'],'kind':'reserved_sport_day',
                'message':f'« {raw_name} » placé le {scheduled}, conformément au jour que vous avez déclaré. Contenu de séance conservé.'})
            session['date']=scheduled
        sessions.append(session)
        slot = session.get('time_slot', 'unspecified')
        slot_label = {'morning':'matin','midday':'midi','evening':'soir'}.get(slot)
        if slot_label and not session.get('notes','').startswith('Créneau : '):
            conditional = sport == 'running' and day.weekday() in constraints.get('conditional_running_weekdays', [])
            prefix = f'Créneau : {slot_label}' + (' (possibilité conditionnelle déclarée ; voir la justification de la séance)' if conditional else '') + '. '
            session['notes'] = prefix + session.get('notes', '')
        is_v3 = 'name' in session
        if is_v3 and 'title' in session:
            raise CoachError(f'Séance {index+1} : nom et titre sont fournis en double.', 400)
        original = session.pop('name') if is_v3 else session.get('title')
        session['title'] = original
        if not isinstance(original, str):
            continue
        try:
            audited = normalize_session(session, strict=False)
        except CoachError:
            continue  # Full validation will produce a contextual, blocking error.
        # An incorrect workload description needs the model to repair the candidate.
        serious = [error for error in audited['integrity']['issues'] if not error.startswith('Le titre annonce')]
        if serious:
            continue
        matches = [] if FRACTION.search(original) else list(SINGLE_TIME.finditer(original))
        mismatch = any(round(float(m.group(1).replace(',', '.'))*60)+int(m.group(3) or 0) != audited['total_seconds']
                       for m in matches) if audited['total_seconds'] is not None else False
        if mismatch and any(explicit_duration_request(messages, round(float(m.group(1).replace(',', '.'))*60)+int(m.group(3) or 0)) for m in matches):
            continue
        if is_v3 or mismatch:
            title = SINGLE_TIME.sub('', original).strip(' ·—–-:,') if matches else original.strip()
            if not title or re.search(r'\b\d+\s*(?:à|–|-)\s*$', title):
                title = {'ef':'Endurance fondamentale', 'recovery':'Footing récupération', 'long':'Endurance longue',
                    'threshold':'Travail au seuil', 'specific':'Allure spécifique', 'vo2':'Intervalles VO₂ max'}.get(session.get('category'), 'Séance')
            work = [b for b in audited['blocks'] if b['phase'] == 'work' and b['repeat'] > 1]
            if len(work) == 1 and not FRACTION.search(title):
                title += ' · ' + fraction_label(work[0])
            if len(title) > 120:
                title = title[:120].rstrip()
            session['title'] = title
            if mismatch:
                computed = duration_label(audited['total_seconds']) if audited['total_seconds'] is not None else 'durée à préciser'
                adjustments.append({'path': f'sessions[{index}].title', 'date': session.get('date'),
                    'original': original, 'display_title': title, 'computed_seconds': audited['total_seconds'],
                    'message': f'« {original} » : libellé harmonisé avec les blocs ({computed}). Aucun bloc ni aucune répétition n’a été modifié.'})
    value['sessions'] = sessions
    if not sessions and any(a.get('kind')=='excluded_running_day' for a in adjustments):
        raise CoachError('Toutes les séances proposées étaient placées sur des jours exclus. Reconstruire une semaine sur les disponibilités déclarées.',400)
    if any(a.get('kind') in ('excluded_running_day','reserved_sport_day','sport_classification') for a in adjustments) and isinstance(value.get('coaching'),dict):
        # A second free-form calendar must not contradict the canonical schedule.
        rationale = 'Le programme ci-dessous reprend les contenus proposés, après application de tes disponibilités explicites. Les changements de placement sont détaillés dans la vérification du programme.\n\n'
        rationale += '\n\n'.join(f'{s["date"]} — {s.get("name",s.get("title","Séance"))} : {s.get("purpose", "Intérêt à préciser avec le coach.")}' for s in sessions)
        value['coaching']['rationale']=rationale[:3500]
    value['summary']=canonical_week_summary(sessions,adjustments)
    return value, adjustments
