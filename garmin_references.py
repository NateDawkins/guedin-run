"""Read Garmin running references, review a bounded snapshot, then apply locally.

No Garmin write endpoints, no LLM and no raw account identifiers are retained.
"""
import json
import math
import statistics
import uuid
from datetime import date, datetime, timedelta, timezone

from athlete_context import stamp, today
from athlete_metrics import REFERENCE_GROUP_FIELDS, validate_metrics
from coach_service import CoachError
from garmin_session import connect


def value_number(value, low, high, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if not low <= value <= high or integer and int(value) != value:
        return None
    return int(value) if integer else float(value)


def known_date(value, current_date):
    if not isinstance(value, str):
        return ''
    try:
        result = date.fromisoformat(value[:10])
        return result.isoformat() if result <= current_date else ''
    except ValueError:
        return ''


def threshold_pace(raw_speed):
    # This particular biometric endpoint returns m/s divided by 10, NOT m/s.
    # https://github.com/arpanghosh8453/garmin-grafana/pull/120
    raw = value_number(raw_speed, .01, 2)
    seconds = 100 / raw if raw else None
    if seconds is None or not 120 <= seconds <= 900:
        return None
    rounded = int(seconds + .5)
    return f'{rounded//60}:{rounded%60:02d}'


def normalize_references(resources, current_date):
    groups, notices = [], []

    def add(key, label, values, summary, source, **metadata):
        try:
            validate_metrics(values, current_date)
        except CoachError:
            notices.append(f'{label} : données incohérentes, non proposées.')
            return
        groups.append({'key': key, 'label': label, 'values': values, 'summary': summary,
                       'provenance': {'source': source, **metadata}})

    zones = resources.get('zones')
    rows = [r for r in zones if isinstance(r, dict)] if isinstance(zones, list) else []
    running = [r for r in rows if r.get('sport') == 'RUNNING']
    default = [r for r in rows if r.get('sport') == 'DEFAULT']
    candidates = running if running else default
    zone = candidates[0] if len(candidates) == 1 else None
    if zone:
        sport = zone['sport']
        is_running = sport == 'RUNNING'
        if not is_running:
            notices.append('Garmin renvoie le profil général (DEFAULT), sans profil course distinct. Son utilisation par la course reste à vérifier sur votre montre.')
        provenance = {'endpoint': 'heartRateZones/v2', 'sport': sport,
                      'inheritance_verified': is_running, 'measurement_date': None}
        maximum = value_number(zone.get('maxHeartRateUsed'), 50, 260, True)
        resting_used = value_number(zone.get('restingHeartRateUsed'), 20, 150, True)
        threshold_used = value_number(zone.get('lactateThresholdHeartRateUsed'), 40, 250, True)
        if maximum is not None:
            add('max_hr', 'FC maximale configurée', {'max_hr': str(maximum), 'max_hr_source': 'garmin', 'max_hr_date': ''},
                f'{maximum} bpm', 'Garmin · valeur configurée, origine de mesure non précisée', **provenance)
        floors = [value_number(zone.get(f'zone{z}Floor'), 20, 260, True) for z in range(1, 6)]
        method = {'HR_MAX': 'max_hr', 'HR_RESERVE': 'hr_reserve', 'LACTATE_THRESHOLD': 'threshold_hr'}.get(zone.get('trainingMethod'))
        if method and all(v is not None for v in floors) and all(a < b for a,b in zip(floors,floors[1:])):
            ceiling = value_number(zone.get('zone5Ceiling'), 20, 260, True) or maximum
            values = {'zone_method': method, 'zones_source': 'garmin', 'zones_date': ''}
            display = []
            for z in range(1, 6):
                lower = floors[z-1]
                upper = floors[z]-1 if z < 5 else ceiling
                if upper is not None and upper > lower:
                    values[f'hr_z{z}_min'],values[f'hr_z{z}_max'] = str(lower),str(upper)
                    display.append(f'Z{z} {lower}–{upper}')
                else:
                    values[f'hr_z{z}_min'],values[f'hr_z{z}_max'] = '', ''
            add('zones', 'Zones cardiaques', values, ' · '.join(display)+' bpm',
                'Garmin · profil course' if is_running else 'Garmin · profil général (DEFAULT)',
                **provenance, method=method,
                reference_bpm={'max_hr': maximum, 'resting_hr': resting_used, 'threshold_hr': threshold_used},
                bounds_rule='Bornes basses Garmin ; plafond = prochaine borne − 1 bpm, Z5 plafonnée à la FC max configurée si aucun plafond explicite.')
        else:
            notices.append('Zones absentes, méthode inconnue ou bornes incomplètes : les zones existantes sont conservées.')
    else:
        notices.append('Aucun profil de zones course ou général non ambigu reçu ; aucun profil vélo ne sera utilisé.')

    raw = resources.get('threshold')
    entries = [r for r in raw if isinstance(r, dict)] if isinstance(raw,list) else []
    for key, field, label in [('threshold_hr','heartRate','FC au seuil lactique'),('threshold','speed','Allure au seuil')]:
        valid = []
        for row in entries:
            measurement_date = known_date(row.get('calendarDate'),current_date)
            if row.get('calendarDate') and not measurement_date:
                continue
            raw_value = row.get(field) if field != 'heartRate' else row.get('heartRate',row.get('hearRate'))
            value = value_number(raw_value,40,250,True) if field=='heartRate' else threshold_pace(raw_value)
            if value is not None:
                valid.append((measurement_date,value))
        if valid:
            measurement_date,value = max(valid,key=lambda pair:pair[0])
            source_key = key+'_source'
            add(key,label,{key:str(value),source_key:'garmin_estimate',key+'_date':measurement_date},
                f'{value} bpm' if field=='heartRate' else f'{value} min/km', 'Garmin · seuil estimé',
                endpoint='latestLactateThreshold',measurement_date=measurement_date or None,
                **({'conversion':'allure en s/km = 100 / speed brut de cet endpoint'} if field=='speed' else {}))
    if not any(g['key']=='threshold' for g in groups):
        notices.append('Allure au seuil indisponible ou hors du format attendu : aucune allure déduite de votre objectif ni de votre VO₂ max.')

    vo2 = resources.get('vo2')
    generic = vo2.get('generic') if isinstance(vo2,dict) else None
    vo2_rows = generic if isinstance(generic,list) else [generic]
    valid_vo2 = []
    for row in vo2_rows:
        if not isinstance(row,dict):
            continue
        measurement_date = known_date(row.get('calendarDate'),current_date)
        if row.get('calendarDate') and not measurement_date:
            continue
        value = value_number(row.get('vo2MaxPreciseValue'),1,100)
        if value is None:
            value = value_number(row.get('vo2MaxValue'),1,100)
        if value is not None:
            valid_vo2.append((measurement_date,value))
    if valid_vo2:
        measurement_date,value = max(valid_vo2,key=lambda pair:pair[0])
        text = f'{value:.2f}'.rstrip('0').rstrip('.')
        add('vo2','VO₂ max course',{'vo2':text,'vo2_source':'garmin_estimate','vo2_date':measurement_date},
            f'{text} ml/kg/min','Garmin · estimation course',endpoint='maxmet/latest · generic',measurement_date=measurement_date or None)

    raw_rest = resources.get('rest')
    daily = {}
    for row in raw_rest if isinstance(raw_rest,list) else []:
        if not isinstance(row,dict):
            continue
        day = known_date(row.get('calendarDate'),current_date)
        value = value_number(row.get('value'),20,150)
        if day and (current_date-timedelta(days=6)).isoformat() <= day and value is not None:
            daily[day] = value
    if daily:
        days = sorted(daily)
        enough = len(days)>=3
        value = statistics.median(daily.values()) if enough else daily[days[-1]]
        value = int(value+.5)
        detail = f'médiane de {len(days)} jours sur les 7 derniers' if enough else 'dernière journée disponible · recul limité'
        add('resting_hr','FC au repos',{'resting_hr':str(value),'resting_hr_source':'garmin','resting_hr_date':days[-1]},
            f'{value} bpm · {detail}','Garmin · valeurs quotidiennes de repos',endpoint='get_rhr_daily',
            measurement_date=days[-1],period_start=days[0],period_end=days[-1],sample_days=len(days),
            aggregation='median' if enough else 'latest_day')
    else:
        notices.append('Aucune FC au repos quotidienne récente : la valeur utilisée dans les réglages de zones ne la remplace pas.')
    return groups,notices


def reference_error(error):
    name = type(error).__name__
    if 'MfaRequired' in name or 'Authentication' in name:
        return 'Connexion Garmin à renouveler avec .\\run-garmin.cmd --interactive.'
    if 'TooManyRequests' in name:
        return 'Garmin limite les requêtes. Attendez avant une nouvelle tentative.'
    return 'Donnée Garmin indisponible pour le moment.'


def read_references(client, current_date):
    """Fetch independently available reference groups without changing the athlete profile."""
    resources, errors = {}, []
    day = current_date.isoformat()
    week_start = (current_date - timedelta(days=6)).isoformat()
    calls = [
        ('zones', 'Zones cardiaques', lambda: client.get_heart_rate_zones_v2(generate_defaults=False)),
        # Raw entries preserve separate dates for heart rate and pace.
        ('threshold', 'Seuil lactique', lambda: client.connectapi(
            f'{client.garmin_connect_biometric_url}/latestLactateThreshold')),
        ('vo2', 'VO₂ max', lambda: client.get_max_metrics_latest(day)),
        ('rest', 'FC au repos', lambda: client.get_rhr_daily(week_start, day)),
    ]
    for key, label, read in calls:
        try:
            resources[key] = read()
        except Exception as error:
            errors.append(f'{label} : {reference_error(error)}')
            if any(term in type(error).__name__ for term in ('Authentication', 'TooManyRequests', 'MfaRequired')):
                break
    groups, notices = normalize_references(resources, current_date)
    return groups, notices, errors


class GarminReferences:
    def __init__(self, athlete, network_lock, client_factory=connect, clock=today):
        self.athlete,self.lock,self.client_factory,self.clock = athlete,network_lock,client_factory,clock
        with athlete.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS garmin_reference_previews (id TEXT PRIMARY KEY, data TEXT NOT NULL)')

    def preview(self):
        if not self.lock.acquire(blocking=False):
            raise CoachError('Une opération Garmin est déjà en cours. Patientez avant d’actualiser vos repères.',409)
        try:
            revision = self.athlete.state()['revision']
            current_date = self.clock()
            try:
                client = self.client_factory()
            except Exception as error:
                raise CoachError(reference_error(error),503) from None
            groups,notices,errors = read_references(client,current_date)
            if not groups:
                raise CoachError('Aucun repère exploitable reçu. Votre profil est conservé. '+(' '.join(errors) if errors else 'Vérifiez les données disponibles dans Garmin Connect.'),503)
            state = self.athlete.state()
            for group in groups:
                fields = REFERENCE_GROUP_FIELDS[group['key']]
                group['current_values'] = {key:state['profile'].get(key,'') for key in group['values']}
                group['has_existing_value'] = any(state['profile'].get(key,'').strip() for key in fields if not key.endswith(('_source','_date')))
                group['selected_by_default'] = not group['has_existing_value'] or group['key'] in state.get('reference_imports',{})
            preview = {'id':str(uuid.uuid4()),'revision':revision,'fetched_at':stamp(),
                       'groups':groups,'notices':notices+errors,'applied':False}
            with self.athlete.connect() as db:
                db.execute('INSERT INTO garmin_reference_previews VALUES (?,?)',(preview['id'],json.dumps(preview,ensure_ascii=False)))
                # Keep a small local audit, not an unbounded biometric history.
                db.execute('DELETE FROM garmin_reference_previews WHERE id NOT IN (SELECT id FROM garmin_reference_previews ORDER BY rowid DESC LIMIT 20)')
            return preview
        finally:
            self.lock.release()

    def apply(self,data):
        keys = data.get('groups')
        if not isinstance(data.get('preview_id'),str) or not isinstance(keys,list) or not keys or any(not isinstance(k,str) for k in keys) or len(keys)!=len(set(keys)):
            raise CoachError('Sélectionnez au moins un repère de l’aperçu.',400)
        keys = sorted(keys)
        with self.athlete.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM garmin_reference_previews WHERE id=?',(data['preview_id'],)).fetchone()
            if not row:
                raise CoachError('Aperçu introuvable. Actualisez à nouveau les repères Garmin.',404)
            preview = json.loads(row[0])
            available = {g['key']:g for g in preview['groups']}
            if set(keys)-available.keys():
                raise CoachError('Repère absent de cet aperçu.',400)
            if preview['applied']:
                if keys!=preview['applied_groups']:
                    raise CoachError('Cet aperçu a déjà été appliqué avec une autre sélection. Actualisez à nouveau.',409)
                return self.athlete.state()
            fetched = datetime.fromisoformat(preview['fetched_at'])
            if datetime.now(timezone.utc)-fetched > timedelta(minutes=30):
                raise CoachError('L’aperçu a expiré. Actualisez les repères Garmin.',409)
            current = json.loads(db.execute('SELECT data FROM athlete WHERE id=1').fetchone()[0])
            if current['revision']!=preview['revision'] or data.get('revision')!=preview['revision']:
                raise CoachError('Le profil a changé depuis cet aperçu. Actualisez les repères avant de les appliquer.',409)
            values = {k:v for key in keys for k,v in available[key]['values'].items()}
            merged = {**current['profile'],**values}
            validate_metrics(merged,self.clock())
            imports = current.setdefault('reference_imports',{})
            for key in keys:
                imports[key] = {**available[key]['provenance'],'fetched_at':preview['fetched_at'],
                                'values':available[key]['values']}
            current.update(profile=merged,source='Profil sportif · saisies utilisateur et repères Garmin',updated=stamp(),revision=current['revision']+1)
            preview.update(applied=True,applied_groups=keys,applied_at=stamp())
            db.execute('UPDATE athlete SET data=? WHERE id=1',(json.dumps(current,ensure_ascii=False),))
            db.execute('UPDATE garmin_reference_previews SET data=? WHERE id=?',(json.dumps(preview,ensure_ascii=False),preview['id']))
        return self.athlete.state()
