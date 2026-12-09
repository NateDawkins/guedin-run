# Serveur MCP Garmin pour ChatGPT

Le serveur utilise FastMCP et Streamable HTTP sur `/mcp`. Il réutilise la session Garmin de Guedin Run, la pagination par dates, les descripteurs des séries, les règles de normalisation des repères et le convertisseur d’entraînements de course. Il s’exécute dans un processus dédié. Les lectures interrogent Garmin Connect à la demande et les outils d’écriture sont désactivés par défaut.

## Installation et session Garmin

Depuis la racine du dépôt, avec Python 3.12 ou ultérieur et l’environnement virtuel `.venv` activé :

```sh
python -m pip install -r requirements-mcp.txt
```

Créer `.env` à partir de `.env.example` si le fichier n’existe pas. Pour initialiser une session ou traiter une demande MFA, renseigner `GARMIN_USERNAME` et `GARMIN_PASSWORD` localement, puis exécuter cette commande de lecture avec le même compte système que le serveur :

```sh
python garmin_probe.py --interactive
```

Le connecteur charge et renouvelle les jetons dans `.local/garmin-tokens/garmin_tokens.json`. Une session valide peut être réutilisée avec les deux variables Garmin vides. En cas d’expiration ou de demande MFA, arrêter le serveur, relancer la commande interactive puis redémarrer. Préserver `.local/` sur un volume persistant, réservé au compte système du serveur. Sous Unix, utiliser un répertoire privé (`0700`) et des fichiers de secrets accessibles uniquement à leur propriétaire (`0600`). Sous Windows, limiter les droits NTFS au compte du service. `.env` et `.local/` sont ignorés par Git.

Exécuter une seule instance MCP par compte Garmin. Si la même installation sert aussi l’application Guedin Run, éviter les opérations Garmin simultanées depuis l’application, la commande interactive et MCP. Chaque processus peut renouveler les jetons et le verrou réseau du MCP est local à son processus.

## OAuth et HTTPS

Ce serveur personnel protège un compte Garmin avec un fournisseur OAuth 2.1 externe. Dans ce fournisseur, enregistrer un client OAuth prédéfini pour ChatGPT et limiter l’autorisation au compte propriétaire. Activer le flux **Authorization Code avec PKCE S256** et publier la découverte OAuth ainsi que les clés publiques JWKS sur HTTPS. Enregistrer l’URI de redirection exacte affichée par ChatGPT pour la connexion.

Le fournisseur doit accepter le paramètre `resource` dans les demandes d’autorisation et de jeton. Pour la ressource `https://garmin.example.com/mcp`, il doit émettre un **jeton d’accès JWT signé en RS256**, avec cette URL dans `aud`, un `iss` correspondant exactement à la découverte publique, un `sub` stable pour le propriétaire, `client_id` ou `azp` correspondant au client prédéfini, une expiration `exp` et le scope `garmin:access`. Ce scope doit figurer dans `scope` ou `scp`. Le serveur publie les métadonnées de la ressource à `/.well-known/oauth-protected-resource/mcp`. Un jeton Garmin ne sert jamais de jeton OAuth pour ChatGPT. [Guide OAuth d’OpenAI](https://developers.openai.com/apps-sdk/build/auth)

Exemple de configuration pour `.env` avec des valeurs fictives :

```dotenv
GUEDIN_MCP_PUBLIC_ORIGIN=https://garmin.example.com
GUEDIN_MCP_OAUTH_ISSUER=https://auth.example.com/realms/guedin
GUEDIN_MCP_OAUTH_JWKS_URL=https://auth.example.com/realms/guedin/jwks
GUEDIN_MCP_OAUTH_SUBJECT=identifiant-stable-du-proprietaire
GUEDIN_MCP_OAUTH_CLIENT_ID=guedin-chatgpt
GUEDIN_MCP_ENABLE_WRITES=false
```

`GUEDIN_MCP_OAUTH_ISSUER` et `GUEDIN_MCP_OAUTH_JWKS_URL` proviennent de la configuration réelle du fournisseur. Si le fournisseur exige un secret pour ce client prédéfini, le configurer dans ChatGPT. Le serveur MCP vérifie les jetons avec la clé publique du fournisseur.

Lancer le processus derrière un proxy inverse HTTPS :

```sh
python garmin_mcp.py --host 127.0.0.1 --port 8766
```

Le proxy doit conserver l’en-tête `Host` public et transmettre `/mcp` ainsi que `/.well-known/oauth-protected-resource/mcp` vers ce processus. Servir ces routes sans mise en cache car les réponses peuvent contenir des données personnelles. Le HTTP local reste sur la boucle locale et ChatGPT utilise l’URL HTTPS publique. L’interface web de Guedin Run peut rester sur son adresse habituelle.

## Connexion à ChatGPT

1. Ouvrir la rubrique **Apps** ou **Plugins** de ChatGPT et créer un serveur MCP personnalisé. Selon le type d’espace, cette action peut se trouver dans les paramètres de l’espace ou nécessiter le mode développeur.
2. Saisir `https://garmin.example.com/mcp`, choisir **OAuth** et configurer le client prédéfini. Copier l’URI de redirection affichée par ChatGPT dans la liste des redirections autorisées chez le fournisseur OAuth.
3. Se connecter au fournisseur avec le compte propriétaire. Ajouter le serveur à une conversation et vérifier une lecture, par exemple « Liste mes activités du 1er au 7 décembre ».
4. Pour activer la création et la planification, définir `GUEDIN_MCP_ENABLE_WRITES=true`, redémarrer le serveur et actualiser les outils dans ChatGPT. N’activer ces outils que pour la connexion personnelle qui doit modifier Garmin.

[Guide des serveurs MCP personnalisés dans ChatGPT](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt-beta)

## Outils MCP

| Outil | Entrées et résultat |
| --- | --- |
| `list_activities` | `start_date`, `end_date` au format `YYYY-MM-DD`, dates locales inclusives, jusqu’à 84 jours et 1 000 activités. `offset` et `limit` paginent la réponse, dans la limite de 100 résultats par page. |
| `get_activity` | `activity_id` issu de la liste. Retourne les mesures du résumé Garmin, selon les champs disponibles. Les durées chronométrée, écoulée et en mouvement sont distinctes. |
| `get_activity_intervals` | `activity_id`. Retourne séparément les tours, splits, splits typés et étapes d’entraînement. Pour paginer, préciser `kind` (`laps`, `splits`, `typed_splits` ou `workout_steps`) et reprendre à son `next_offset`. Chaque collection de premier niveau accepte jusqu’à 200 éléments par page. `status` indique si la ressource est disponible, absente ou reçue dans un format inconnu. `truncated` signale une réponse limitée pour les structures imbriquées. Un tour peut correspondre à un tour automatique de la montre. |
| `get_activity_series` | `activity_id`, `offset`, `limit` (500 maximum). L’allure est exprimée en s/km et vaut `null` à l’arrêt. Les cadences sont exprimées en pas/min pour la course et en tr/min pour le vélo. La fréquence cardiaque est en bpm, la puissance en watts et l’altitude en mètres. Reprendre à `next_offset` jusqu’à `null`. Les absences restent `null`, les zéros de puissance et de cadence sont conservés. Garmin peut sous-échantillonner la trace. |
| `get_physiological_references` | Sans argument. Retourne les repères disponibles, leur provenance et leurs dates, dont le seuil lactique, la VO₂max, les zones et la FC au repos. Les résultats peuvent être partiels suivant les données renvoyées par Garmin. |
| `create_running_workout` | `name_date`, `title`, `blocks`, ainsi que `category` et `notes` facultatifs. Crée un entraînement dans la bibliothèque et retourne `workout_id` après relecture de ses étapes. `name_date` sert au nom court Garmin. |
| `schedule_running_workout` | `workout_id` et `scheduled_date` (`YYYY-MM-DD`). Planifie l’entraînement de course et vérifie que l’entrée apparaît dans le calendrier Garmin. |

Les réponses d’activité excluent les coordonnées GPS, les fichiers FIT et les identifiants de profil Garmin. Les pages sont des lectures de l’état courant de Garmin. Relancer la liste depuis le premier résultat si des activités ont changé pendant la pagination.

Exemple d’arguments pour `create_running_workout` :

```json
{
  "name_date": "2026-12-15",
  "title": "Intervalles au seuil",
  "category": "threshold",
  "blocks": [
    {"phase": "warmup", "label": "Échauffement", "duration_seconds": 900, "target": "6:15–6:30 min/km"},
    {"phase": "work", "label": "Seuil", "distance_meters": 1000, "repetitions": 3,
     "recovery_seconds": 120, "target": "5:00–5:10 min/km", "recovery_target": "6:20 min/km"},
    {"phase": "cooldown", "label": "Retour au calme", "duration_seconds": 600, "target": "6:15–6:30 min/km"}
  ]
}
```

Chaque bloc définit une durée **ou** une distance par répétition. Comme dans Guedin Run, une allure explicite est requise pour chaque bloc et pour les récupérations entre fractions. Les boucles sont créées au format natif Garmin. La création ne planifie pas la séance. La planification ne déclenche pas d’envoi direct vers la montre.

Les tentatives d’écriture sont conservées dans `.local/garmin-mcp.sqlite3`. Après une réponse perdue, renvoyer les mêmes arguments pour relire la bibliothèque ou le calendrier. Si l’opération reste incertaine, vérifier Garmin Connect manuellement. Préserver ce journal lors des redéploiements. Si un entraînement ou sa planification a été supprimé manuellement après le premier appel, créer ou replanifier manuellement dans Garmin Connect pour éviter un doublon lié à une tentative incertaine.

## Tests

```sh
python -m unittest discover -s tests -v
```

La suite MCP exerce le protocole Streamable HTTP, les métadonnées OAuth, le rejet des requêtes non autorisées, les lectures et la reprise après interruption des deux écritures. Elle utilise des données fictives et un faux client Garmin. La connexion à un fournisseur OAuth déployé et à ChatGPT se vérifie après configuration des URL et du client OAuth réels.
