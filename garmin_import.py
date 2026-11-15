"""Import Garmin activity results into a private local SQLite database."""

import argparse
from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sqlite3
import zipfile

from garminconnect import Garmin, GarminConnectNotFoundError, GarminConnectTooManyRequestsError
from garminconnect import GarminConnectAuthenticationError, GarminConnectConnectionError
from garminconnect.activity_details import parse_activity_detail_metrics

from garmin_session import ROOT, MfaRequired, connect

DATABASE = ROOT / '.local' / 'activities.sqlite3'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def open_database(path=DATABASE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS activities (
            activity_id INTEGER PRIMARY KEY,
            listing_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS resources (
            activity_id INTEGER NOT NULL REFERENCES activities(activity_id),
            name TEXT NOT NULL,
            data_json TEXT,
            data_blob BLOB,
            status TEXT NOT NULL,
            error_type TEXT,
            attempted_at TEXT NOT NULL,
            succeeded_at TEXT,
            PRIMARY KEY(activity_id, name)
        );
        CREATE TABLE IF NOT EXISTS samples (
            activity_id INTEGER NOT NULL REFERENCES activities(activity_id),
            sample_index INTEGER NOT NULL,
            metrics_json TEXT NOT NULL,
            PRIMARY KEY(activity_id, sample_index)
        );
        PRAGMA user_version=1;
    ''')
    return db


def original_file(client, activity_id):
    data = client.download_activity(str(activity_id), dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
    if not isinstance(data, bytes) or not data:
        raise ValueError('Empty original file')
    # Garmin can return an archive or a FIT file. Never extract paths from ZIP.
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if not any(n.lower().endswith('.fit') for n in archive.namelist()):
                raise ValueError('Original archive has no FIT file')
    elif len(data) < 12 or data[8:12] != b'.FIT':
        raise ValueError('Unexpected original file format')
    return data


def fetch_resources(client, activity_id):
    # Large chart limit reduces downsampling; the original FIT is preserved as well.
    return {
        'summary': lambda: client.get_activity(str(activity_id)),
        'details': lambda: client.get_activity_details(str(activity_id), maxchart=100000, maxpoly=100000),
        'splits': lambda: client.get_activity_splits(str(activity_id)),
        'laps': lambda: client.get_activity_laps(activity_id),
        'workout_steps': lambda: client.get_activity_step_details(activity_id),
        'hr_zones': lambda: client.get_activity_hr_in_timezones(str(activity_id)),
        'power_zones': lambda: client.get_activity_power_in_timezones(str(activity_id)),
        'weather': lambda: client.get_activity_weather(str(activity_id)),
        'original_fit': lambda: original_file(client, activity_id),
    }


def import_activity(db, client, listing, refresh=False, refresh_resources=(), resource_names=None):
    activity_id = int(listing['activityId'])
    if activity_id <= 0:
        raise ValueError('Invalid activity ID')
    with db:
        db.execute('''INSERT INTO activities VALUES (?, ?, ?)
            ON CONFLICT(activity_id) DO UPDATE SET
            listing_json=excluded.listing_json, updated_at=excluded.updated_at''',
                   (activity_id, encode(listing), now()))
    counts = {'downloaded': 0, 'cached': 0, 'unavailable': 0, 'errors': 0}
    for name, fetch in fetch_resources(client, activity_id).items():
        if resource_names is not None and name not in resource_names:
            continue
        previous = db.execute('SELECT status FROM resources WHERE activity_id=? AND name=?',
                              (activity_id, name)).fetchone()
        if not refresh and name not in refresh_resources and previous and previous[0] in ('ok', 'unavailable'):
            counts['cached'] += 1
            continue
        try:
            result = fetch()
            if result is None:
                raise GarminConnectNotFoundError('No data')
            if name != 'original_fit' and not isinstance(result, (dict, list)):
                raise ValueError('Unexpected resource shape')
            if name in ('summary', 'details') and not isinstance(result, dict):
                raise ValueError('Expected object')
            if name == 'summary' and int(result.get('activityId', 0)) != activity_id:
                raise ValueError('Activity identity mismatch')
            samples = parse_activity_detail_metrics(result) if name == 'details' else None
            stamp = now()
            with db:
                db.execute('''INSERT INTO resources VALUES (?, ?, ?, ?, 'ok', NULL, ?, ?)
                    ON CONFLICT(activity_id,name) DO UPDATE SET
                    data_json=excluded.data_json, data_blob=excluded.data_blob,
                    status='ok', error_type=NULL, attempted_at=excluded.attempted_at,
                    succeeded_at=excluded.succeeded_at''',
                           (activity_id, name, None if isinstance(result, bytes) else encode(result),
                            result if isinstance(result, bytes) else None, stamp, stamp))
                if samples is not None:
                    db.execute('DELETE FROM samples WHERE activity_id=?', (activity_id,))
                    db.executemany('INSERT INTO samples VALUES (?, ?, ?)',
                                   ((activity_id, i, encode(s)) for i, s in enumerate(samples)))
            counts['downloaded'] += 1
        except (GarminConnectTooManyRequestsError, GarminConnectAuthenticationError):
            raise
        except Exception as exc:
            status = 'unavailable' if isinstance(exc, GarminConnectNotFoundError) else 'error'
            with db:
                # Keep the last successful data if a refresh fails.
                db.execute('''INSERT INTO resources
                    (activity_id,name,status,error_type,attempted_at) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(activity_id,name) DO UPDATE SET status=excluded.status,
                    error_type=excluded.error_type, attempted_at=excluded.attempted_at''',
                           (activity_id, name, status, type(exc).__name__, now()))
            counts['unavailable' if status == 'unavailable' else 'errors'] += 1
    return counts


def inventory(db):
    result = {'activity_count': db.execute('SELECT COUNT(*) FROM activities').fetchone()[0],
              'sample_count': db.execute('SELECT COUNT(*) FROM samples').fetchone()[0],
              'resources': {}, 'metric_channels': []}
    for name, status, count in db.execute('SELECT name,status,COUNT(*) FROM resources GROUP BY name,status'):
        result['resources'].setdefault(name, {})[status] = count
    channels = {}
    for (raw,) in db.execute("SELECT data_json FROM resources WHERE name='details' AND data_json IS NOT NULL"):
        for descriptor in json.loads(raw).get('metricDescriptors') or []:
            key = descriptor.get('key')
            if key:
                channels[key] = descriptor.get('unit')
    result['metric_channels'] = [{'key': k, 'unit': v} for k, v in sorted(channels.items())]
    return result


def export_activity(db, activity_id, directory):
    """Export one activity for analysis, preserving units and resource freshness."""
    row = db.execute('SELECT listing_json FROM activities WHERE activity_id=?', (activity_id,)).fetchone()
    if row is None:
        raise ValueError('Activity not imported')
    document = {'schema_version': 1, 'activity_id': activity_id,
                'listing': json.loads(row[0]), 'resources': {},
                'samples': [], 'exported_at_utc': now()}
    for name, raw, blob, status, error, attempted, succeeded in db.execute(
            '''SELECT name,data_json,data_blob,status,error_type,attempted_at,succeeded_at
               FROM resources WHERE activity_id=?''', (activity_id,)):
        resource = {'status': status, 'error_type': error, 'attempted_at_utc': attempted,
                    'succeeded_at_utc': succeeded}
        if raw is not None:
            resource['data'] = json.loads(raw)
        if blob is not None:
            resource['stored_binary_bytes'] = len(blob)
        document['resources'][name] = resource
    document['samples'] = [json.loads(row[0]) for row in db.execute(
        'SELECT metrics_json FROM samples WHERE activity_id=? ORDER BY sample_index', (activity_id,))]
    document['series_notes'] = (
        'Garmin chart values are preserved as returned, with descriptors in resources.details. '
        'Do not apply unit.factor blindly: sampled distance/duration/speed were already in m/s/mps '
        'on the tested activities. Missing values remain null or absent. '
        'Chart completeness is not guaranteed; original FIT bytes are retained in SQLite. '
        'Durations (timer, elapsed, moving) are distinct. Data may include precise GPS coordinates.'
    )
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'activity-{activity_id}.json'
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(encode(document), encoding='utf-8')
    temporary.replace(path)
    return path


def activity_list(client, limit, offset=0):
    remaining = limit
    while remaining:
        size = min(20, remaining)
        batch = client.get_activities(offset, size)
        if isinstance(batch, dict):
            batch = batch.get('activityList')
        if not isinstance(batch, list):
            raise ValueError('Invalid activity list')
        if not batch:
            break
        yield from batch
        remaining -= len(batch)
        offset += len(batch)
        if len(batch) < size:
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=3, help='Nombre d activites recentes (1 a 1000).')
    parser.add_argument('--offset', type=int, default=0, help='Decalage dans l historique.')
    parser.add_argument('--activity-id', type=int, help='Importer une activite precise.')
    parser.add_argument('--refresh', action='store_true', help='Actualiser les ressources deja importees.')
    parser.add_argument('--interactive', action='store_true', help='Saisie du code MFA dans le terminal.')
    parser.add_argument('--inventory', action='store_true', help='Inventaire local sans connexion Garmin.')
    parser.add_argument('--export-id', type=int, help='Export JSON local pour analyse, sans connexion Garmin.')
    args = parser.parse_args()
    if (not 1 <= args.limit <= 1000 or args.offset < 0
            or (args.activity_id is not None and args.activity_id <= 0)
            or (args.export_id is not None and args.export_id <= 0)):
        parser.error('Limite, decalage ou identifiant invalide.')
    try:
        with open_database() as db:
            if args.export_id:
                export_activity(db, args.export_id, ROOT / '.local' / 'exports')
                print('Export JSON prive ecrit dans .local/exports.')
                return 0
            if args.inventory:
                print(json.dumps(inventory(db), ensure_ascii=True, indent=2))
                return 0
            client = connect(args.interactive)
            activities = ([{'activityId': args.activity_id}] if args.activity_id else
                          activity_list(client, args.limit, args.offset))
            failures = 0
            for index, listing in enumerate(activities, 1):
                counts = import_activity(db, client, listing, args.refresh)
                export_activity(db, int(listing['activityId']), ROOT / '.local' / 'exports')
                failures += counts['errors']
                print(f'Activite {index} : {counts}', flush=True)
            report = inventory(db)
            report['last_run_at_utc'] = now()
            report['last_run_errors'] = failures
            (ROOT / '.local' / 'import-report.json').write_text(encode(report), encoding='utf-8')
            print(f"Stockage local : {report['activity_count']} activites, {report['sample_count']} echantillons.")
            print('Aucune modification du compte Garmin. Rapport : .local/import-report.json')
            return 1 if failures else 0
    except MfaRequired:
        print('MFA requis : .\\import-garmin.cmd --interactive')
        return 3
    except GarminConnectTooManyRequestsError:
        print('Limite Garmin atteinte. Import arrete ; donnees precedentes conservees.')
        return 4
    except (GarminConnectAuthenticationError, GarminConnectConnectionError) as exc:
        print(f'Connexion Garmin impossible ({type(exc).__name__}).')
        return 5
    except (KeyboardInterrupt, EOFError):
        print('Import interrompu ; ressources deja enregistrees conservees.')
        return 130
    except Exception as exc:
        print(f'Import interrompu ({type(exc).__name__}). Details sensibles masques.')
        return 7


if __name__ == '__main__':
    raise SystemExit(main())
