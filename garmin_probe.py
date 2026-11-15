"""Prototype Garmin en lecture seule : connexion, appareils et activites."""

import argparse
import json
from pathlib import Path

from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)
from garmin_session import connect, MfaRequired

ROOT = Path(__file__).resolve().parent
TOKENS = ROOT / '.local' / 'garmin-tokens'
REPORT = ROOT / '.local' / 'connection-report.json'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interactive', action='store_true',
                        help='Autoriser la saisie masquee du code MFA dans le terminal.')
    parser.add_argument('--count', type=int, choices=range(1, 11), default=3,
                        help='Nombre d activites recentes a lire (1 a 10).')
    args = parser.parse_args()
    try:
        auth_mode = 'session_enregistree_ou_renouvelee' if (TOKENS / 'garmin_tokens.json').is_file() else 'identifiants'
        client = connect(interactive=args.interactive)

        devices = client.get_devices()
        activities = client.get_activities(0, args.count)
        if not isinstance(devices, list) or not isinstance(activities, list):
            print('Connexion obtenue, mais format de reponse inattendu. Aucun rapport ecrit.')
            return 7
        # Rapport volontairement minimal : aucun GPS, identifiant de compte ou jeton.
        report = {
            'connected': True,
            'auth_mode': auth_mode,
            'devices': [{'model': d.get('productDisplayName') or d.get('deviceType') or 'inconnu'}
                        for d in devices],
            'activities': [{
                'type': a.get('activityType', {}).get('typeKey'),
                'distance_m': a.get('distance'),
                'duration_s': a.get('duration'),
            } for a in activities],
        }
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print('Connexion Garmin reussie.')
        print(f'Appareils accessibles : {len(devices)} ; activites lues : {len(activities)}.')
        print('Rapport minimal : .local/connection-report.json')
        print('Aucun entrainement cree ou envoye.')
        return 0
    except MfaRequired:
        print('Code MFA requis. Relancer dans un terminal : .\\run-garmin.cmd --interactive')
        return 3
    except GarminConnectTooManyRequestsError:
        print('Limite Garmin atteinte. Arret sans nouvelle tentative automatique.')
        return 4
    except GarminConnectAuthenticationError:
        print('Authentification refusee ou session expiree. Verifier les acces Garmin.')
        return 5
    except GarminConnectConnectionError:
        print('Connexion Garmin indisponible ou bloquee. Arret sans nouvelle tentative automatique.')
        return 6
    except (KeyboardInterrupt, EOFError):
        print('Connexion interrompue.')
        return 130
    except Exception as exc:
        print(f'Echec du prototype ({type(exc).__name__}). Details sensibles masques.')
        return 7


if __name__ == '__main__':
    raise SystemExit(main())
