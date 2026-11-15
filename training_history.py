"""Bounded, deterministic summaries of imported history, without GPS or inferred physiology."""
import json
import sqlite3
from contextlib import closing
from datetime import date,timedelta

from coach_service import CoachError


def totals(activities):
    from activity_calendar import sport_family
    groups={}
    for activity in activities:
        group=groups.setdefault(sport_family(activity['sport']),{'count':0,'distance_m':0,'duration_s':0,'missing_distance_count':0,'missing_duration_count':0})
        group['count']+=1
        for field,missing in [('distance_m','missing_distance_count'),('duration_s','missing_duration_count')]:
            if activity[field] is None:group[missing]+=1
            else:group[field]+=activity[field]
    for group in groups.values():
        for field,missing in [('distance_m','missing_distance_count'),('duration_s','missing_duration_count')]:
            if group[missing]==group['count']:group[field]=None
    return groups


def import_windows(path):
    if not path.exists():return []
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='activity_import_windows'").fetchone():return []
        return [json.loads(row[0]) for row in db.execute('SELECT data FROM activity_import_windows ORDER BY rowid DESC LIMIT 300')]


def coverage(windows,start,end):
    expected={start+timedelta(days=i) for i in range((end-start).days+1)}
    listed,summarized=set(),set();listed_dates={};summary_dates={}
    for window in windows:
        if not window.get('listing_complete'):continue
        first=max(start,date.fromisoformat(window['start']));last=min(end,date.fromisoformat(window['end']))
        if last<first:continue
        days={first+timedelta(days=i) for i in range((last-first).days+1)}
        listed|=days
        for day in days:listed_dates[day]=max(listed_dates.get(day,''),window['checked_at'])
        if window.get('summary_complete'):
            summarized|=days
            for day in days:summary_dates[day]=max(summary_dates.get(day,''),window['checked_at'])
    proof=summary_dates if expected<=summarized else listed_dates
    return {'listing_verified':expected<=listed,'summaries_verified':expected<=summarized,
            'last_checked_at':min(proof[day] for day in expected) if expected<=proof.keys() else None,'through':end.isoformat(),
            'meaning':'Période parcourue dans Garmin à la date indiquée ; des activités peuvent avoir été ajoutées, modifiées ou supprimées depuis. Les anciennes activités locales ne sont pas supprimées automatiquement.'}


def history_summary(athlete,as_of,weeks=8):
    if type(weeks) is not int or not 1<=weeks<=12:raise CoachError('Choisissez entre une et douze semaines.',400)
    monday=as_of-timedelta(days=as_of.weekday());start=monday-timedelta(weeks=weeks-1)
    activities=athlete.activities(limit=1001,start=start.isoformat(),end=as_of.isoformat())
    if len(activities)>1000:raise CoachError('Plus de 1 000 activités sur cette période. Réduisez la période pour obtenir une synthèse complète.',400)
    windows=import_windows(athlete.activities_file);rows=[]
    for index in range(weeks):
        first=start+timedelta(weeks=index);last=first+timedelta(days=6)
        items=[a for a in activities if a.get('date') and first.isoformat()<=a['date'][:10]<=min(last,as_of).isoformat()]
        rows.append({'week_start':first.isoformat(),'week_end':last.isoformat(),'provisional':last>=as_of,
                     'activity_count':len(items),'with_note_count':sum(bool(a['note']) for a in items),
                     'by_sport':totals(items),'coverage':coverage(windows,first,min(last,as_of))})
    completed=[w for w in rows if not w['provisional']]
    comparison={'running_distance_change_m':None,'running_distance_change_percent':None,
                'meaning':'Comparaison limitée aux deux dernières semaines terminées, avec listes et résumés vérifiés. Ce n’est pas une mesure de progression physiologique.'}
    if len(completed)>=2:
        previous,current=completed[-2:]
        def running_distance(week):
            if not week['coverage']['summaries_verified']:return None
            group=week['by_sport'].get('running')
            return 0 if group is None else None if group['missing_distance_count'] else group['distance_m']
        a,b=running_distance(previous),running_distance(current)
        if a is not None and b is not None:
            comparison.update(previous_week=previous['week_start'],current_week=current['week_start'],running_distance_change_m=b-a,
                running_distance_change_percent=round((b-a)/a*100,1) if a>0 else None)
    return {'start':start.isoformat(),'end':as_of.isoformat(),'weeks':rows,'totals_by_sport':totals(activities),
            'activity_count':len(activities),'weeks_with_running':sum(w['by_sport'].get('running',{}).get('count',0)>0 for w in rows),
            'verified_week_count':sum(w['coverage']['summaries_verified'] for w in rows),'comparison':comparison,
            'limits':['Synthèse des activités importées, y compris sans débrief. Une période non vérifiée peut être incomplète ; une semaine vide n’est alors pas une preuve de repos.',
                      'La semaine en cours est provisoire. Les sports et les valeurs manquantes restent distingués.',
                      'Le volume observé ne suffit pas à déduire un gain de forme, une allure cible ou une tolérance à la charge. Aucun diagnostic ni adaptation automatique.']}
