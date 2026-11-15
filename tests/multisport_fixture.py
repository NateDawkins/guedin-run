"""Fictitious contract data shared by transport, browser and opt-in live checks."""
import copy

CONTEXT = {'kind':'test', 'profile':{'frequency':'2'},
           'planning':{'today':'2026-11-15','weeks':[{'week_start':'2026-11-16','sessions':[]}]},
           'planning_request':{'requires_running':True, 'requested_running_sessions':2,
                               'max_running_sessions':2, 'blocked_running_weekdays':[0,1,2,3,5],
                               'reserved_sport_weekdays':{'climbing':1}}}
MESSAGE = ('Test technique fictif : prépare mon entraînement de la semaine du 16 novembre 2026. '
           'Je souhaite 2 sorties de course. Exactement trois activités de 60 secondes, un bloc chacune : '
           'mardi 17 escalade, vendredi 20 footing facile, dimanche 22 footing facile. '
           'Utilise propose_week, explications courtes. Aucun programme personnel à appliquer.')


def session(day, name, sport):
    return {'date':day,'time_slot':'unspecified','name':name,'sport':sport,
            'category':'ef' if sport == 'running' else 'other',
            'notes':'Séance fictive de recette.', 'purpose':'Vérifier le contrat de programme.',
            'blocks':[{'phase':'work','label':'Test technique','duration_seconds':60,
                       'distance_meters':None,'repetitions':1,'recovery_seconds':0,
                       'target':'Libre','recovery_target':''}]}


def candidate(broken=False):
    climbing = session('2026-11-17','Escalade fictive','climbing')
    return {'week_start':'2026-11-16',
            'coaching':{'title':'Recette fictive','objective':'Vérifier trois dates distinctes.',
                        'rationale':'Trois activités sur trois jours distincts.',
                        'progression':'Validation de structure uniquement.',
                        'adaptation':'Aucune activité personnelle modifiée.'},
            'sessions':[copy.deepcopy(climbing) for _ in range(3)] if broken else [climbing,
                        session('2026-11-20','Footing fictif vendredi','running'),
                        session('2026-11-22','Footing fictif dimanche','running')]}
