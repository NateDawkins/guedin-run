"""Whitelisted, bounded evidence for post-activity analysis. Never export GPS or raw FIT."""
import json
import sqlite3
import statistics
from contextlib import closing
from pathlib import Path

from athlete_context import number
from activity_analysis_windows import minute_windows, environmental_context, channel_summary


LAP_FIELDS = {'lapIndex': 'index', 'distance': 'distance_m', 'duration': 'timer_duration_s',
              'elapsedDuration': 'elapsed_duration_s', 'movingDuration': 'moving_duration_s',
              'averageSpeed': 'average_speed_mps', 'averageHR': 'average_hr_bpm', 'maxHR': 'max_hr_bpm',
              'elevationGain': 'elevation_gain_m', 'elevationLoss': 'elevation_loss_m',
              'averageRunCadence': 'average_cadence_spm', 'averagePower': 'average_power_w',
              'maxPower': 'max_power_w', 'avgGradeAdjustedSpeed': 'grade_adjusted_speed_mps',
              'groundContactTime': 'ground_contact_ms', 'strideLength': 'stride_length_cm',
              'verticalOscillation': 'vertical_oscillation_cm'}


def pace_label(seconds):
    if seconds is None or seconds <= 0:
        return None
    value = round(seconds)
    return f'{value//60}:{value%60:02d}/km'


def duration_label(seconds):
    if seconds is None or seconds < 0:
        return None
    value = round(seconds)
    return f'{value//60} min' + (f' {value%60} s' if value%60 else '')


def details_for(path, activity_id):
    result = {'laps': [], 'series': {'sample_count': 0}, 'resources': [], 'limits': []}
    if not Path(path).exists():
        result['limits'].append('Aucune base détaillée disponible.')
        return result
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        for name in ('laps', 'splits', 'details', 'weather', 'hr_zones'):
            row = db.execute('SELECT data_json,status,succeeded_at FROM resources WHERE activity_id=? AND name=?', (activity_id,name)).fetchone()
            if not row:
                result['resources'].append({'name': name, 'status': 'not_imported'})
                continue
            result['resources'].append({'name': name, 'status': row[1], 'imported_at': row[2], 'cached_data_available': bool(row[0])})
            if row[1] != 'ok':
                result['limits'].append(f'{name} : dernière récupération {row[1]}, les éventuelles données précédentes peuvent être anciennes.')
            if name in ('weather', 'hr_zones') and row[0]:
                result[name] = environmental_context(name, json.loads(row[0]))
            if name not in ('laps', 'splits') or result['laps'] or not row[0]:
                continue
            raw = json.loads(row[0])
            if not isinstance(raw, dict) or str(raw.get('activityId', activity_id)) != str(activity_id):
                continue
            laps = raw.get('lapDTOs')
            if not isinstance(laps, list):
                continue
            result['lap_source'] = name
            result['lap_count'] = len(laps)
            result['laps_truncated'] = len(laps) > 200
            for lap in laps[:200]:
                if not isinstance(lap, dict):
                    continue
                item = {dest: number(lap.get(key)) for key,dest in LAP_FIELDS.items()}
                intensity = lap.get('intensityType')
                item['intensity'] = intensity[:40] if isinstance(intensity, str) else None
                speed = item['average_speed_mps']
                item['pace_s_per_km'] = round(1000/speed,1) if speed and speed > 0 else None
                item['pace_display'] = pace_label(item['pace_s_per_km'])
                item['duration_display'] = duration_label(item['timer_duration_s'])
                result['laps'].append(item)
        has_samples = db.execute("SELECT 1 FROM sqlite_master WHERE name='samples'").fetchone()
        if has_samples:
            total = db.execute('SELECT COUNT(*) FROM samples WHERE activity_id=?', (activity_id,)).fetchone()[0]
            speeds, hearts, buckets, records = [], [], [], []
            for index,(raw,) in enumerate(db.execute('SELECT metrics_json FROM samples WHERE activity_id=? ORDER BY sample_index LIMIT 100000', (activity_id,))):
                data = json.loads(raw)
                records.append(data)
                speed, hr, elapsed = number(data.get('directSpeed')), number(data.get('directHeartRate')), number(data.get('sumDuration'))
                if speed is not None and speed > 0:
                    speeds.append(speed)
                if hr is not None and hr > 0:
                    hearts.append(hr)
                buckets.append((elapsed, speed, hr))
            series = {'sample_count': total, 'examined_samples': len(buckets), 'truncated': total > len(buckets),
                      'valid_moving_speed_samples': len(speeds), 'valid_hr_samples': len(hearts),
                      'median_moving_speed_mps': round(statistics.median(speeds),3) if speeds else None,
                      'median_hr_bpm': round(statistics.median(hearts),1) if hearts else None,
                      'method': 'Statistiques des échantillons, non pondérées dans le temps ; ne remplacent pas les moyennes Garmin. Vitesse nulle exclue de la médiane en mouvement.'}
            times = [t for t,_,_ in buckets if t is not None and t >= 0]
            maximum = max(times, default=0)
            if maximum:
                series['quarters'] = []
                for quarter in range(4):
                    subset = [(v,h) for t,v,h in buckets if t is not None and min(3,int(t/maximum*4)) == quarter]
                    vs = [v for v,_ in subset if v is not None and v > 0]
                    hs = [h for _,h in subset if h is not None and h > 0]
                    series['quarters'].append({'quarter': quarter+1, 'sample_count': len(subset),
                        'median_moving_speed_mps': round(statistics.median(vs),3) if vs else None,
                        'median_hr_bpm': round(statistics.median(hs),1) if hs else None})
            series['minute_windows'] = minute_windows(records)
            series['channel_summary'] = channel_summary(records)
            result['series'] = series
    result['limits'] += ['Un tour Garmin n’est pas automatiquement une fraction du programme. Aucun alignement automatique des fractions n’est affirmé.',
                         'Les statistiques par quart ne constituent pas une mesure de dérive cardiaque corrigée de l’allure, du terrain ou des pauses.']
    active = [lap for lap in result['laps'] if (lap['intensity'] or '').upper() in ('ACTIVE','INTERVAL')]
    paces = [lap['pace_s_per_km'] for lap in active if lap['pace_s_per_km'] is not None]
    distances = [lap['distance_m'] for lap in active if lap['distance_m'] is not None]
    heart_rates = [lap['average_hr_bpm'] for lap in active if lap['average_hr_bpm'] is not None]
    result['computed_observations'] = {
        'garmin_active_lap_count':len(active),
        'active_lap_mean_pace_spread_s_per_km':round(max(paces)-min(paces),1) if len(paces)==len(active) and paces else None,
        'active_lap_distance_spread_m':max(distances)-min(distances) if len(distances)==len(active) and distances else None,
        'active_lap_mean_hr_spread_bpm':max(heart_rates)-min(heart_rates) if len(heart_rates)==len(active) and heart_rates else None,
        'interpretation':'Un écart de zéro signifie aucune différence entre les moyennes de ces tours. Cela ne prouve ni stabilité à chaque instant, ni récupération suffisante, ni maîtrise énergétique. Un écart nul ne doit pas être décrit comme une variation de quelques mètres.'}
    return result
