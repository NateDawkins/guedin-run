"""Conservative, conversation-scoped guards grounded in explicit user availability."""
import re
import unicodedata
from datetime import date

DAYS = ('lundi','mardi','mercredi','jeudi','vendredi','samedi','dimanche')
DAY_PATTERN = '|'.join(DAYS)


def plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if not unicodedata.combining(c))


def request_constraints(context, messages):
    blocked, evidence, reserved = set(), [], {}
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
        for match in re.finditer(r'('+DAY_PATTERN+r')((?:(?!'+DAY_PATTERN+r')[^.!?\n]){0,70})', text):
            if re.search(r'\boff\b|ne (?:peux|pourrai|pourrais) pas|pas (?:dispo|disponible)|indisponible', match.group(2)):
                blocked.add(DAYS.index(match.group(1)))
                evidence.append({'kind':'availability','source':'message utilisateur','quote':raw[match.start():match.end()]})
            if 'escalade' in match.group(2) and not re.search(r'pas d.escalade|escalade annulee', match.group(2)):
                reserved['climbing'] = DAYS.index(match.group(1))
        blocked.difference_update(reopened)
        for match in re.finditer(r'(?:je veux|je souhaite|je prevois|passer a|limiter a)\s+(\d+)\s*(?:sorties|seances)\s+(?:de\s+)?(?:course|running)', text):
            number = int(match.group(1))
            if 1 <= number <= 14:
                maximum = number
    return {'blocked_running_weekdays':sorted(blocked),'max_running_sessions':maximum,'evidence':evidence[-8:],
        'reserved_sport_weekdays':reserved,
        'source_scope':'Disponibilités explicites récentes de cette discussion (14 jours maximum).'}


def effective_sport(session):
    name = plain(str(session.get('name',session.get('title',''))))
    if re.search(r'\bfooting\b|course a pied|\brunning\b',name) or session.get('category') in ('ef','long','threshold','specific','vo2','recovery'):
        return 'running'
    if 'escalade' in name:
        return 'climbing'
    return session.get('sport')


def constraint_errors(sessions, constraints):
    if not constraints:
        return []
    errors = []
    running = [s for s in sessions if effective_sport(s) == 'running']
    maximum = constraints.get('max_running_sessions')
    if maximum is not None and len(running) > maximum:
        errors.append({'path':'sessions','error':f'La semaine propose {len(running)} sorties de course ; le profil ou la demande en prévoit au maximum {maximum}. Demander confirmation avant une augmentation.'})
    for index, session in enumerate(sessions):
        sport = effective_sport(session)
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
