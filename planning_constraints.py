"""Conservative, conversation-scoped guards grounded in explicit user availability."""
import re
import json
import unicodedata
from datetime import date

DAYS = ('lundi','mardi','mercredi','jeudi','vendredi','samedi','dimanche')
DAY_PATTERN = '|'.join(DAYS)
DAY_LIST = r'(?:' + DAY_PATTERN + r')(?:\s*(?:,|et|ou)\s*(?:le\s+)?(?:' + DAY_PATTERN + r'))*'


def plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if not unicodedata.combining(c))


def request_constraints(context, messages):
    blocked, evidence, reserved = set(), [], {}
    slots, conditional = {}, set()
    require_running = False
    requested_runs = None
    frequency = str(context.get('profile', {}).get('frequency', ''))
    counts = [int(n) for n in re.findall(r'\d+', frequency)]
    maximum = max(counts) if counts and all(1 <= n <= 14 for n in counts) else None
    if maximum:
        evidence.append({'kind':'running_frequency','source':'profil déclaré','quote':frequency})
    for message in messages:
        if message.get('role') != 'user':
            continue
        if message.get('created') and context.get('as_of'):
            try:
                age=(date.fromisoformat(context['as_of'])-date.fromisoformat(message['created'][:10])).days
                if age > 14:
                    continue
            except (TypeError, ValueError):
                continue
        raw = message.get('content', '')
        text = plain(raw)
        if (re.search(r'prepar|propos|programme|entrainement', text) and 'semaine' in text
                and (re.search(r'course|courir|entrainement', text) or counts and 'programme' in text)):
            require_running = True
        if re.search(r'aucune (?:seance|sortie) de course|ajoute.{0,30}(?:course|footing)|pas de (?:course|footing).{0,30}(?:semaine|programme)', text):
            require_running = True
        if re.search(r'semaine (?:de )?repos complet|(?:uniquement|seulement|juste) (?:de l.|l.)escalade|sans (?:aucune )?course cette semaine', text) and not re.search(r'aucune (?:seance|sortie) de course|tu (?:as|m.as|m.a)|\?', text):
            require_running = False
            requested_runs = None
        # A later explicit availability correction overrides an earlier exclusion.
        reopened = set()
        for match in re.finditer(r'(?:finalement|desormais|en fait)[^.!?\n]{0,35}(?:dispo|disponible|peux courir)[^.!?\n]{0,25}('+DAY_PATTERN+r')', text):
            reopened.add(DAYS.index(match.group(1)))
        for match in re.finditer(r'(?:finalement|desormais|en fait)[^.!?\n]{0,20}('+DAY_PATTERN+r')[^.!?\n]{0,30}(?:je (?:suis|serai) (?:dispo|disponible)|je peux courir)', text):
            reopened.add(DAYS.index(match.group(1)))
        for match in re.finditer(r'(?:hormis|sauf|excepte|indisponible(?:s)?)[^.!?\n]{0,180}', text):
            days = {DAYS.index(d) for d in re.findall(DAY_PATTERN, match.group())}
            blocked.update(days)
            if days:
                evidence.append({'kind':'availability','source':'message utilisateur','quote':raw[match.start():match.end()]})
        # Keep coordinated days together: "mercredi et jeudi je ne pourrai pas".
        for match in re.finditer(r'(' + DAY_LIST + r')\s+(?:je\s+)?(?:ne (?:peux|pourrai|pourrais) pas|pas dispo(?:nible)?|off\b)', text):
            blocked.update(DAYS.index(d) for d in re.findall(DAY_PATTERN, match.group(1)))
            evidence.append({'kind':'availability','source':'message utilisateur','quote':match.group()})
        for match in re.finditer(r'je ne (?:peux|pourrai|pourrais) pas\s+(?:courir\s+)?(?:les?\s+)?(' + DAY_LIST + r')', text):
            blocked.update(DAYS.index(d) for d in re.findall(DAY_PATTERN, match.group(1)))
            evidence.append({'kind':'availability','source':'message utilisateur','quote':match.group()})
        for match in re.finditer(r'('+DAY_PATTERN+r')((?:(?!'+DAY_PATTERN+r')[^.!?\n]){0,70})', text):
            if re.search(r'\boff\b|ne (?:peux|pourrai|pourrais) pas|pas (?:dispo|disponible)|indisponible', match.group(2)):
                blocked.add(DAYS.index(match.group(1)))
                evidence.append({'kind':'availability','source':'message utilisateur','quote':raw[match.start():match.end()]})
            if 'escalade' in match.group(2) and not re.search(r'pas d.escalade|escalade annulee', match.group(2)):
                reserved['climbing'] = DAYS.index(match.group(1))
        # Evening-only restrictions require a stated alternative slot, not an
        # arbitrary time. Alternatives remain conditional, never assumed confirmed.
        bridge = r'(?:(?!' + DAY_PATTERN + r')[^.!?\n]){0,45}'
        unavailable = r'(?:ne (?:peux|pourrai|pourrais) pas|pas dispo(?:nible)?|indisponible)'
        for pattern in (r'(' + DAY_LIST + r')' + bridge + unavailable + bridge + r'\bsoirs?\b',
                        r'(' + DAY_LIST + r')' + bridge + r'\bsoirs?\b' + bridge + unavailable):
            for match in re.finditer(pattern, text):
                days = {DAYS.index(d) for d in re.findall(DAY_PATTERN, match.group(1))}
                for day in days:
                    slots[str(day)] = ['morning', 'midday']
                conditional.update(days)
                blocked.difference_update(days)
        # A lunchtime exception is not unlimited availability. Preserve the slot
        # and its conditional nature instead of excluding the whole day.
        if 'midi' in text and re.search(r'soir|uniquement|seulement', text):
            midday_days = set()
            for pattern in (r'\bmidi\b' + bridge + r'(' + DAY_LIST + r')',
                            r'(' + DAY_LIST + r')' + bridge + r'\bmidi\b'):
                for match in re.finditer(pattern, text):
                    midday_days.update(DAYS.index(d) for d in re.findall(DAY_PATTERN, match.group(1)))
            for day in midday_days:
                slots[str(day)] = ['midday']
            blocked.difference_update(midday_days)
            if re.search(r'pourrais|pourrait|peut-etre|si.{0,60}coherent|eventuellement', text):
                conditional.update(midday_days)
            evidence.append({'kind':'time_slots','source':'message utilisateur','quote':raw[:1200]})
        blocked.difference_update(reopened)
        for day in reopened:
            slots.pop(str(day), None)
            conditional.discard(day)
        for match in re.finditer(r'(?:je veux|je souhaite|je prevois|passer a|limiter a)\s+(\d+)\s*(?:sorties|seances)\s+(?:de\s+)?(?:course|running)', text):
            number = int(match.group(1))
            if 1 <= number <= 14:
                maximum = number
                requested_runs = None if 'limiter a' in match.group() else number
                require_running = True
    return {'blocked_running_weekdays':sorted(blocked),'max_running_sessions':maximum,'evidence':evidence[-8:],
        'requires_running':require_running, 'running_time_slots':slots,
        'requested_running_sessions':requested_runs,
        'conditional_running_weekdays':sorted(conditional),
        'reserved_sport_weekdays':reserved,
        'source_scope':'Disponibilités explicites récentes de cette discussion (14 jours maximum).'}


def effective_sport(session):
    name = plain(str(session.get('name',session.get('title',''))))
    if re.search(r'\bfooting\b|course a pied|\brunning\b',name) or session.get('category') in ('ef','long','threshold','specific','vo2','recovery'):
        return 'running'
    if 'escalade' in name:
        return 'climbing'
    return session.get('sport')


def explanation_errors(sessions, coaching):
    """Catch direct schedule claims; do not guess physiological or future intent."""
    text = plain(coaching.get('rationale', ''))
    running = sum(effective_sport(s) == 'running' for s in sessions)
    errors = []
    numbers = {'une':1, 'un':1, 'deux':2, 'trois':3, 'quatre':4, 'cinq':5, 'six':6, 'sept':7}
    for sentence in re.split(r'[.!?\n]', text):
        if re.search(r'\b(?:ajoute|propose|prevois|programme|comprend|contient)\b', sentence):
            match = re.search(r'\b(\d+|une|deux|trois|quatre|cinq|six|sept)\s+(?:sorties? de course|footings?|sorties? faciles?)\b', sentence)
            if match and not re.search(DAY_PATTERN, sentence):
                count = numbers.get(match.group(1), int(match.group(1)) if match.group(1).isdigit() else 0)
                if count != running:
                    errors.append({'path':'coaching.rationale','error':f"L’explication annonce {count} sorties, mais le programme contient {running} sorties de course."})
            elif not running and re.search(r'\b(?:ajoute|programme|prevois|propose)\s+(?:des|les|plusieurs)\s+(?:sorties|footings)', sentence):
                errors.append({'path':'coaching.rationale','error':"L’explication annonce des sorties absentes du programme. Corriger ensemble les séances et leur explication."})
    return errors


def constraint_errors(sessions, constraints):
    constraints = constraints or {}
    errors = []
    seen = set()
    for index, session in enumerate(sessions):
        # Compare normalized content, not titles, notes or generated IDs.
        identity = json.dumps([session['date'], effective_sport(session), session.get('blocks')], sort_keys=True)
        if identity in seen:
            errors.append({'path':f'sessions[{index}]','date':session['date'],
                           'error':'Séance en doublon : même date, même sport et mêmes blocs. Reconstruire la semaine demandée, pas réduire le nombre de copies.'})
        seen.add(identity)
    running = [s for s in sessions if effective_sport(s) == 'running']
    if constraints.get('requires_running') and not running:
        errors.append({'path':'sessions','error':'La demande prévoit de la course mais la proposition ne contient aucune sortie de course. Proposer une semaine cohérente ou expliquer pourquoi elle ne peut pas être préparée, sans annoncer des séances absentes.'})
    requested = constraints.get('requested_running_sessions')
    if requested is not None and len(running) != requested:
        errors.append({'path':'sessions','error':f'La demande explicite prévoit {requested} sorties de course ; la proposition en contient {len(running)}. Reconstruire la semaine complète ou demander une clarification.'})
    maximum = constraints.get('max_running_sessions')
    if maximum is not None and len(running) > maximum:
        errors.append({'path':'sessions','error':f'La semaine propose {len(running)} sorties de course ; le profil ou la demande en prévoit au maximum {maximum}. Demander confirmation avant une augmentation.'})
    for index, session in enumerate(sessions):
        sport = effective_sport(session)
        weekday = date.fromisoformat(session['date']).weekday()
        allowed_slots = constraints.get('running_time_slots', {}).get(str(weekday))
        if sport == 'running' and allowed_slots and session.get('time_slot', 'unspecified') not in allowed_slots:
            errors.append({'path':f'sessions[{index}].time_slot','date':session['date'],
                           'error':f'Le créneau de course doit respecter la disponibilité déclarée : {", ".join(allowed_slots)}. Indiquer explicitement ce créneau, pas une disponibilité toute la journée.'})
        if sport != session.get('sport'):
            errors.append({'path':f'sessions[{index}].sport','date':session['date'],'title':session.get('title'),
                'error':'Le sport déclaré ne correspond pas au contenu de la séance.'})
        if sport == 'running' and date.fromisoformat(session['date']).weekday() in constraints.get('blocked_running_weekdays', []):
            errors.append({'path':f'sessions[{index}]','date':session['date'],'title':session.get('title'),
                'error':f'{session["date"]} : une course est placée sur un jour explicitement exclu par l’utilisateur.'})
        reserved = constraints.get('reserved_sport_weekdays',{}).get(sport)
        if reserved is not None and date.fromisoformat(session['date']).weekday() != reserved:
            errors.append({'path':f'sessions[{index}].date','date':session['date'],'title':session.get('title'),
                'error':'Cet autre sport a été déplacé par rapport au jour explicitement déclaré par l’utilisateur.'})
    return errors
