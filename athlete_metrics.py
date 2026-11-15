"""Declared running references, with provenance; never estimate HRmax from age or an activity peak."""
import re
from datetime import date

from coach_service import CoachError

REFERENCE_KEYS = ('max_hr','resting_hr','threshold_hr','threshold','vo2','vma')
SOURCE_KEYS = {f'{key}_source' for key in REFERENCE_KEYS} | {'zones_source'}
DATE_KEYS = {f'{key}_date' for key in REFERENCE_KEYS} | {'zones_date','reference_date'}
ZONE_KEYS = {f'hr_z{zone}_{edge}' for zone in range(1,6) for edge in ('min','max')}
EXTRA_PROFILE_KEYS = {'max_hr','resting_hr','threshold_hr','vma','easy_pace','reference_context','zone_method','hr_sensor'} | SOURCE_KEYS | DATE_KEYS | ZONE_KEYS
REFERENCE_GROUP_FIELDS = {key:{key,key+'_source',key+'_date'} for key in ('max_hr','resting_hr','threshold_hr','threshold','vo2')}
REFERENCE_GROUP_FIELDS['zones'] = ZONE_KEYS | {'zone_method','zones_source','zones_date'}
SOURCE_CHOICES = {
    'max_hr_source':{'','unknown','measured_test','garmin_estimate','garmin','observed_activity','formula','manual'},
    'resting_hr_source':{'','unknown','measured_test','garmin','manual'},
    'threshold_hr_source':{'','unknown','measured_test','garmin_estimate','manual'},
    'threshold_source':{'','unknown','measured_test','garmin_estimate','manual'},
    'vo2_source':{'','unknown','measured_test','garmin_estimate','manual'},
    'vma_source':{'','unknown','measured_test','formula','manual'},
    'zones_source':{'','unknown','measured_test','garmin','manual'},
}
METHODS = {'','unknown','max_hr','hr_reserve','threshold_hr','custom_bpm'}
SENSORS = {'','unknown','wrist_optical','chest_strap','arm_optical','mixed'}


def numeric(profile, key):
    try:
        value = profile.get(key,'').strip().replace(',','.')
        return float(value) if value else None
    except (ValueError,AttributeError):
        return None


def validate_metrics(profile, current_date):
    for key,low,high in [('max_hr',50,260),('resting_hr',20,150),('threshold_hr',40,250)]+[(key,20,260) for key in sorted(ZONE_KEYS)]:
        value = profile.get(key,'').strip()
        if value and (not re.fullmatch(r'\d{2,3}',value) or not low<=int(value)<=high):
            raise CoachError('Les fréquences cardiaques doivent être des nombres entiers en bpm dans les limites du formulaire.',400)
    maximum,rest,threshold = (numeric(profile,k) for k in ('max_hr','resting_hr','threshold_hr'))
    if maximum is not None and rest is not None and rest>=maximum:
        raise CoachError('La FC au repos doit être inférieure à la FC maximale de référence.',400)
    if threshold is not None and ((maximum is not None and threshold>=maximum) or (rest is not None and threshold<=rest)):
        raise CoachError('Vérifiez les références : la FC au seuil doit se situer entre la FC au repos et la FC maximale lorsqu’elles sont renseignées.',400)
    if profile.get('vma','').strip():
        value=numeric(profile,'vma')
        if value is None or not 3<=value<=35:
            raise CoachError('La VMA doit être comprise entre 3 et 35 km/h, ou laissée vide.',400)
    for key in SOURCE_KEYS:
        if profile.get(key,'') not in SOURCE_CHOICES[key]:
            raise CoachError('Origine de mesure inconnue.',400)
    if profile.get('zone_method','') not in METHODS or profile.get('hr_sensor','') not in SENSORS:
        raise CoachError('Méthode de zones ou capteur inconnu.',400)
    for key in DATE_KEYS:
        value=profile.get(key,'').strip()
        if value:
            try:
                measured=date.fromisoformat(value)
                if measured.isoformat()!=value or measured>current_date:
                    raise ValueError()
            except ValueError:
                raise CoachError('La date d’un repère doit être une date passée ou celle du jour.',400) from None
    previous_upper=None
    for zone in range(1,6):
        lower,upper = (numeric(profile,f'hr_z{zone}_{edge}') for edge in ('min','max'))
        if (lower is None)!=(upper is None):
            raise CoachError(f'Renseignez les deux bornes de Z{zone}, ou laissez-les toutes deux vides.',400)
        if lower is not None:
            if lower>=upper or previous_upper is not None and lower<previous_upper:
                raise CoachError('Les bornes des zones doivent être croissantes, sans chevauchement hors frontière commune.',400)
            previous_upper=upper


def heart_rate_reference(profile, imports=None):
    imports = imports or {}
    def ref(key):
        return {'bpm':numeric(profile,key),'source':profile.get(key+'_source') or 'unknown','date':profile.get(key+'_date') or None,
                'garmin_import':imports.get(key)}
    zones=[]
    for zone in range(1,6):
        lower,upper=(numeric(profile,f'hr_z{zone}_{edge}') for edge in ('min','max'))
        if lower is not None and upper is not None:
            zones.append({'zone':zone,'min_bpm':lower,'max_bpm':upper})
    return {'max_hr':ref('max_hr'),'resting_hr':ref('resting_hr'),'threshold_hr':ref('threshold_hr'),
            'zone_method':profile.get('zone_method') or 'unknown','zones_bpm':zones,
            'zones_source':profile.get('zones_source') or 'unknown','zones_date':profile.get('zones_date') or None,
            'zones_garmin_import':imports.get('zones'),
            'usual_sensor':profile.get('hr_sensor') or 'unknown',
            'limits':['Références saisies ou importées ; voir origine, date de mesure connue et date de récupération. Une configuration Garmin ne prouve pas la méthode de mesure.',
                      'Un maximum observé dans une activité ne prouve pas la FC maximale réelle. Une formule ou une estimation Garmin reste une estimation.',
                      'Les zones sont saisies ou importées. Un profil Garmin DEFAULT reste général : son héritage par la course n’est pas vérifié. Les références utilisées pour ces zones peuvent différer des références du profil actuel. Ne pas assimiler une zone à un seuil physiologique certain.',
                      'Le capteur habituel déclaré ne garantit pas le capteur utilisé pour une activité précise. Les frontières de zones ne doivent pas être interprétées à un bpm près.']}


def cardiac_comparison(activity, reference):
    maximum,rest,threshold=(reference[key]['bpm'] for key in ('max_hr','resting_hr','threshold_hr'))
    mean,peak=activity.get('average_hr_bpm'),activity.get('max_hr_bpm')
    def ratio(value,baseline):
        return round(value/baseline*100,1) if value is not None and baseline is not None and baseline>0 else None
    return {'mean_percent_declared_max_hr':ratio(mean,maximum),'peak_percent_declared_max_hr':ratio(peak,maximum),
            'mean_percent_declared_threshold_hr':ratio(mean,threshold),
            'mean_percent_declared_hr_reserve':round((mean-rest)/(maximum-rest)*100,1) if mean is not None and rest is not None and maximum is not None and maximum>rest else None,
            'observed_peak_exceeds_reference':peak is not None and maximum is not None and peak>maximum,
            'limits':'Rapports calculés par rapport aux références déclarées et à leur source. Une moyenne ne donne pas le temps passé dans les zones et ne suffit pas à juger si une séance est adaptée. Aucune classification automatique EF/seuil.'}
