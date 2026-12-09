# Guedin Run — maquette et prototype Garmin

[Installer le serveur MCP Garmin pour ChatGPT](docs/GARMIN_MCP.md) pour consulter les activités et repères Garmin, créer des entraînements de course et les planifier.

## Allures pour la montre — 22 novembre 2026

Les propositions de course en mode personnel exigent une allure (`m:ss min/km`) ou une plage (`m:ss–m:ss min/km`) pour chaque bloc, échauffement et retour au calme compris, et chaque récupération entre fractions. Les repères disponibles guident la proposition. Si un repère fiable manque, le coach doit demander une précision. Les autres sports restent au calendrier sans cible d’allure obligatoire.

Garmin reçoit des cibles d’allure programmées pour chaque étape, avec les durées, distances et répétitions prévues. Une séance déjà validée qui manque de cibles affiche **Compléter les allures avec le coach** avant un nouvel envoi. Le bouton prépare un brouillon pour corriger les allures de la semaine à partir des séances existantes. La correction reste une proposition à examiner et accepter. Les séances déjà enregistrées et les reçus Garmin restent consultables. Les transferts engagés avec un reçu conservent leur format et leurs cibles d’origine.

## Génération des semaines multisports — 15 novembre 2026

Le format de `propose_week` utilise désormais **un seul schéma de séance** avec un champ sport, au lieu de variantes `anyOf` par sport dans le tableau. Une comparaison ciblée avec le modèle du projet a reproduit trois escalades le mardi avec l'ancien format, puis les trois activités distinctes attendues avec le format unique. Deux autres générations réelles avec le nouveau format ont confirmé mardi escalade, vendredi course et dimanche course. Ces essais utilisent uniquement des activités fictives de 60 secondes ; aucune séance personnelle n'est créée.

L'API contraint toujours les dates à l'horizon autorisé et les sports possibles. Les relations date/sport/créneau figurent explicitement dans les instructions et sont vérifiées par l'application, ainsi que l'appartenance à la semaine choisie, les doublons, les sorties demandées et l'acceptation explicite. Un modèle peut encore produire une proposition invalide : elle reste bloquée et ne modifie pas le calendrier. La version serveur est `running-coach-v7-flat-multisport`.

Validation : **176 tests Python**, **32 tests JavaScript**, et un parcours **Playwright/Edge** en stockage temporaire séparé. Le parcours part d'une réponse API erronée, vérifie le blocage, reprend la proposition, examine les trois dates distinctes, accepte uniquement dans la base fictive et retrouve la semaine après rechargement. Les réponses API du navigateur sont simulées ; les générations réelles sont testées séparément. Aperçu fictif : [proposition récupérée](docs/previews/multisport-recovery.png).

Pour reproduire les contrôles sans appels externes :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/*.test.cjs
Push-Location tests/browser
npm ci
npm test
Pop-Location
```

Le test navigateur utilise Microsoft Edge installé et Python dans `.venv`. Il écoute sur le port local 8879 (configurable avec `GUEDIN_TEST_PORT`) et refuse de réutiliser un serveur déjà présent. Il ne consulte ni la clé OpenAI ni les bases personnelles. Le contrôle d'intégration réel est volontairement séparé et payant : `.\.venv\Scripts\python.exe tests/check_multisport_live.py --live` effectue au maximum deux appels avec des données fictives. Il n'est jamais exécuté par `unittest` ou Playwright.

## Programmes cohérents et disponibilités par créneau — 15 novembre 2026

Les propositions bloquent désormais les doublons de même date, sport et blocs, même sous deux titres différents. Une demande identifiée de semaine avec course ne peut plus être satisfaite par seulement de l'escalade ; un nombre de sorties explicitement demandé est vérifié sans imposer le minimum de fréquence du profil. Le repos explicitement demandé reste possible. Toutes les erreurs détectées de répartition quotidienne sont transmises avec les sorties manquantes pour reconstruire la demande complète, au lieu de simplement réduire les copies jusqu'à deux par jour. Une seule tentative automatique de correction reste autorisée ; une réponse encore invalide n'est pas proposée à l'acceptation.

L'explication commence par un comptage calculé depuis les séances réelles. Les annonces directes de sorties absentes et certains nombres de sorties contradictoires dans la justification sont bloqués. Ce contrôle déterministe porte sur des formulations explicites, pas sur toutes les nuances possibles d'un récit ; il ne garantit pas la qualité sportive de la réponse du modèle.

Les jours coordonnés (« mercredi et jeudi je ne pourrai pas courir ») restent ensemble. Les restrictions de soir et exceptions de midi sont distinctes d'une indisponibilité totale. Le champ `time_slot` (matin/midi/soir/non précisé) est transmis au modèle, conservé jusqu'à l'acceptation et affiché dans les consignes. Un créneau restreint doit être précisé ; les possibilités conditionnelles sont signalées, justifiées par le coach et restent à examiner avant acceptation. Une disponibilité large explicitement corrigée peut rouvrir le jour. L'extraction est bornée à des formulations françaises explicites et à cette discussion : en cas d'ambiguïté, le coach doit demander une précision. Aucune mémoire durable n'est créée.

Les anciennes propositions en attente sont revérifiées avec leur demande enregistrée : les doublons et programmes sans la course demandée deviennent non acceptables, sans réécriture des conversations ni modification du calendrier personnel. Redémarrer `run-app.cmd`, puis demander une nouvelle proposition complète dans la discussion. Aucun programme n'est appliqué automatiquement. La limite de sortie reste 6 500 tokens, distincte de la taille du contexte ; elle n'était pas à l'origine de l'incident.

Version du coach : `running-coach-v6-coherent-planning`. Validation hors connexion : 174 tests Python et 32 tests JavaScript réussis, dont reproduction synthétique des copies d'escalade, réparation complète, blocage d'une réparation incomplète, créneaux et revalidation des anciennes propositions. Aucun appel OpenAI, modification Garmin ou transfert montre pour ces validations.

## Contexte des analyses enrichi — 15 novembre 2026

Les nouvelles analyses individuelles reçoivent des fenêtres de **60 secondes de durée chronométrée Garmin** : FC (dont médianes des quinze premières/dernières secondes), vitesse avec arrêts conservés, altitude, température du capteur, puissance, cadence, vitesse ajustée à la pente et certaines dynamiques de course, selon disponibilité. Les statistiques sont non pondérées ; elles ne remplacent pas les moyennes Garmin. Les fenêtres sont [début, fin[, sans interpolation, avec compteurs de valeurs valides, trous et temps rejetés. Les canaux absents restent inconnus. Limites explicites : 100 000 échantillons examinés, 360 fenêtres (six premières heures), 200 tours ; la dernière fenêtre peut être partielle. Aucune série brute, coordonnée GPS ou fichier FIT n'est transmis.

Les tours ajoutent D+/D−, puissance, cadence et dynamiques disponibles. Ils restent distincts des fractions prévues : aucune correspondance automatique n'est affirmée. Le programme associé par l'utilisateur reste fourni pour comparer intention et réalisé. Les temps par zone cardiaque proviennent de l'activité Garmin avec leurs bornes, sans supposer qu'elles correspondent au profil actuel. La météo associée est filtrée ; lorsque ses unités ne sont pas confirmées, température et vent bruts ne doivent pas être interprétés quantitativement. La température du capteur est distincte de la météo. Les amplitudes d'altitude ne sont pas un calcul de D+ cumulé ; aucune dérive corrigée ni mesure validée de récupération n'est déduite.

Le contexte ajoute jusqu'à cinq résumés et ressentis antérieurs de même sport, de distance ±20 %, sur les 56 jours précédents (1 000 activités examinées maximum). Cela ne garantit pas des conditions ou efforts comparables. Le profil, les mémoires actives et le recul de huit semaines restent fournis. Les bilans hebdomadaires ajoutent des compléments compacts pour vingt activités au maximum, sans chronologies par minute ; leurs totaux continuent à inclure toutes les activités.

L'import historique par période reste limité aux résumés. Pour récupérer les détails d'une activité ancienne : `.\import-garmin.cmd --activity-id IDENTIFIANT` (remplacer IDENTIFIANT par son numéro Garmin). L'analyse ne déclenche aucun import réseau. La nouvelle version est `post-activity-v7-minute-context` ; les analyses enregistrées ne sont ni réécrites ni régénérées automatiquement, et leur contexte sauvegardé reste consultable.

Validation : 156 tests Python hors connexion réussis, dont limites de fenêtres, trous, valeurs absentes, filtrage des données privées, zones, transmission au coach simulé et invalidation des analyses après modification des données. Vérification locale sur trois imports : agrégats produits sans coordonnées GPS ; aucun appel OpenAI ou Garmin.



## Plusieurs objectifs de course — 9 novembre 2026

Le profil permet désormais d’ajouter plusieurs courses et de les retrouver par année sur l’accueil, dans le programme et dans le contexte du coach. Chaque fiche précise le nom, le format (route, trail, backyard ou autre), la priorité A/B/C, une date exacte ou seulement un mois, la distance et le dénivelé s’ils sont connus, un temps visé facultatif, l’intention de résultat et le contexte de la course. Une date peut rester à confirmer. Pour une backyard, une intention en boucles, durée ou distance est un texte déclaré : aucune distance totale n’est déduite du format.

Le **cap actuel** est choisi par l’utilisateur, ou suit automatiquement la prochaine course active datée. Les autres courses restent prises en compte. Une course passée n’est pas une échéance future. L’archivage retire un objectif des prochains contextes et reste réversible ; les échanges, analyses et séances déjà enregistrés conservent leur historique. Limites : trente objectifs actifs, cent conservés au total.

L’objectif existant est migré une seule fois, sans perte de ses valeurs ; son identifiant reste stable après redémarrage. Les écritures sont vérifiées avec la révision du profil pour éviter qu’une fiche ouverte ailleurs écrase des changements récents. Les anciens formulaires d’objectif modifient le cap courant sans remplacer la liste. L’API `/api/goals` conserve les mêmes protections d’origine que les autres écritures.

Toutes les courses actives, leurs priorités et la précision de leurs dates sont transmises aux discussions et aux analyses d’activité et de semaine. Le coach doit articuler les préparations, expliquer les compromis et demander les références manquantes. Un mois ne permet pas de J− exact ni d’affûtage au jour près. Le programme reste limité aux deux semaines autorisées, avec examen puis acceptation explicite ; enregistrer un objectif ne crée ni séance, ni transfert Garmin. Versions : `running-coach-v5-race-goals` et `post-activity-v6-race-goals`.

Validation : 150 tests Python et 32 tests JavaScript réussis ; essai réel du coach sur deux courses fictives, avec prise en compte de la backyard de juin et du semi de septembre. Le parcours navigateur utilise un stockage de test séparé : aucun exemple de course 2027 n’est ajouté au profil personnel. Une sauvegarde SQLite privée précède la migration.

## Voix Guedin : coaching et roast complice — 4 novembre 2026

L’application et le coach adoptent un humour de club : environ 70 % de fond utile et 30 % de piquant dans l’esprit, sans quota mécanique de mots ni vanne obligatoire. Les textes d’accueil, de programme, de profil et de conversation comportent quelques tacles ; les boutons, formulaires, erreurs et données techniques restent explicites.

La charte commune `docs/GUEDIN_VOICE.md` est transmise à chaque appel du coach, y compris les propositions de programme, analyses d’activité et bilans hebdomadaires. Le coach personnalise les piques uniquement à partir de faits connus, varie les formulations, explique les notions techniques avant une éventuelle chute et respecte immédiatement une demande de ton sérieux. Les blessures, symptômes, handicap, physique et caractéristiques sensibles sont exclus du roast. Aucun humour ne doit culpabiliser le repos, une sortie lente ou un débrief absent, ni encourager à forcer. Une question de santé reçoit une réponse entièrement sérieuse.

Les séances Garmin, titres techniques, paramètres, calculs, zones, dates et consignes d’exécution gardent leur précision. Le ton change pour les nouvelles réponses ; les analyses et discussions déjà enregistrées ne sont pas réécrites. Versions : `running-coach-v4-guedin` et `post-activity-v5-guedin`. Le modèle reste GPT-6.1 Terra, raisonnement faible.

Validation : 134 tests Python et 28 tests JavaScript réussis, puis quatre appels réels avec des données fictives (explication technique, roast lié au contexte, douleur sans humour, demande de sérieux respectée). Aucun envoi Garmin ni nouvelle discussion personnelle créés pour ces essais. Aperçu : `docs/previews/guedin-coach-roast.jpg`. La charte est jointe aux instructions de chaque requête, conformément aux [recommandations OpenAI sur le cadrage du ton](https://developers.openai.com/api/docs/guides/prompting).

L’identité de la maquette reprend désormais la famille Guedin : noir violacé, doré chaud, touches prune et violettes, titres à empattements et mascotte sportive. **Guedin s’écrit sans accent.** Cliquer sur la mascotte du logo, de l’accueil ou du coach lance un court cycle où ses mains poussent les roues. L’animation respecte le réglage du profil et la préférence système de réduction des mouvements.

Les illustrations sont conservées dans `web/assets/` : une mascotte fixe et une planche de quatre poses. Le thème et les interactions d’identité sont dans `web/guedin.css` et `web/guedin.js`. Les données de démonstration conservées dans le navigateur restent accessibles après le changement de nom.

## Noms courts des entraînements Garmin — 3 novembre 2026

Les nouveaux transferts utilisent **TYPE JJ/MM** : `EF 03/11`, `SL 08/11`, `SEUIL 05/11`, `AS10 07/11`, `VO2 06/11` ou `REC 04/11`. Une allure spécifique sans distance explicite dans le titre reste `AS` ; un titre explicitant semi ou marathon permet `AS21` ou `AS42`. Les autres courses restent `CAP`. Le nom définitif apparaît dans l’aperçu avant confirmation. La date ISO complète et le titre détaillé restent dans la description.

Une autre séance du même type le même jour reçoit `v2`, puis `v3`, etc., selon les transferts déjà préparés localement. Le nom reste limité à quinze caractères (99 versions maximum). Un identifiant stable dans la description permet de retrouver une création dont la réponse a été perdue, sans confondre deux entraînements portant un nom semblable. La relecture vérifie cette identité en plus des blocs. Un autre entraînement Garmin avec le même début de nom bloque le transfert pour éviter une confusion sur la montre. [Précaution Garmin sur les noms identiques](https://support.garmin.com/en-SG/?faq=2EaZK5PnIa5vXugCP1IVH8).

Le format `running-transfer-v3-short-names` conserve les boucles natives. Les reçus existants en versions 1 et 2 reprennent leur nom, leur payload et leur empreinte d’origine : aucun entraînement déjà transféré n’est recréé pour le renommer. Pour une séance déjà présente dans Connect, ouvrir **Entraînement et planification → Entraînements → séance → Modifier**, changer le nom, enregistrer puis envoyer à la montre et synchroniser. [Modification d’un entraînement Garmin](https://support.garmin.com/en-US/?faq=AKrcvoAoRU5on8maIsjwz6).

Validation : 133 tests Python passent, dont noms par catégorie, suffixes de version, conservation des formats antérieurs, identité à la relecture, collisions et reprise après perte de réponse. Le programme personnel et les reçus existants restent identiques après redémarrage ; aucun entraînement réel n’a été créé pour ces essais.

## Modèle du coach — 3 novembre 2026

Le coach utilise désormais **`gpt-6.1-terra`**, avec **`reasoning.effort=low`** dans l’API Responses. Ce réglage est partagé par les discussions, les analyses individuelles et hebdomadaires, et les propositions de programme. Le modèle de transcription reste `gpt-transcribe`. Les anciennes réponses gardent le modèle enregistré lors de leur génération ; le changement n’applique aucun programme et ne régénère aucune analyse automatiquement.

Configuration serveur : `OPENAI_COACH_MODEL=gpt-6.1-terra` et `OPENAI_COACH_REASONING_EFFORT=low` dans `.env`. Redémarrer `run-app.cmd` après changement ; `/api/health` expose le modèle et l’effort actifs, sans clé. La reprise d’un appel API tient compte de l’effort afin de ne pas réutiliser une tentative avec un autre réglage. Le plafond de 6 500 tokens générés reste conservé ; avec un modèle de raisonnement, il comprend aussi les tokens de raisonnement. [Fiche officielle Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra).

Validation : 127 tests Python, dont transmission de l’effort aux analyses et aux outils de planning et séparation des reprises selon l’effort. Deux appels API réels sur profil fictif ont validé une réponse d’analyse et une proposition structurée de trois minutes, restée en attente dans un stockage isolé. Aucun programme personnel n’a été accepté ni envoyé à Garmin pour ces essais. Le serveur relancé confirme `gpt-6.1-terra` et `low` via `/api/health`.

## Du bilan au programme et historique de huit semaines — 2 novembre 2026

La fiche de bilan propose **Préparer la semaine suivante à partir de ce bilan** et **Adapter mon programme**, même sans analyse IA enregistrée. Ces actions ouvrent une discussion persistante et un brouillon modifiable, sans appel OpenAI. Le coach reçoit le réalisé complet de la semaine (jusqu’à 200 activités), les ressentis disponibles, l’éventuelle analyse avec son état d’ancienneté, les repères actuels et la synthèse de huit semaines. La semaine cible est contrôlée dans le schéma du modèle, à la validation et à l’acceptation. Une discussion dont la cible est passée doit être reprise depuis un bilan récent. L’aperçu, l’acceptation du planning et l’envoi Garmin restent des actions distinctes.

**Mes activités → Consulter les huit semaines** présente les volumes et nombres de séances par semaine et par sport, les ressentis disponibles et la couverture des imports. La semaine en cours est provisoire. Une période non vérifiée peut être incomplète : aucune absence locale n’est interprétée comme du repos. Les variations de volume entre les deux dernières semaines terminées ne sont calculées que lorsque les listes, résumés et distances nécessaires sont vérifiés ; elles ne prouvent pas un gain de forme.

**Compléter les huit semaines depuis Garmin**, ou la vérification d’une semaine dans son bilan, lance un import par dates inclusives. Les pages de vingt sont parcourues jusqu’à une page vide, avec détection des doublons et une limite explicite de 1 000 activités. Le serveur autorise au maximum 84 jours par demande dans les douze derniers mois. L’import conserve les identifiants, notes et associations existants, et ne supprime pas les activités locales absentes d’une nouvelle liste Garmin. Il actualise les résumés uniquement : les FIT et séries détaillées ne sont pas téléchargés pour tout l’historique. La limite des vingt résumés affichés récemment ne limite plus le recul du coach.

Le suivi du travail est persisté et partage le verrou des autres opérations Garmin. Les périodes parcourues sont consignées dans `activity_import_windows` de la base d’activités ; la liste et les résumés ont des états distincts. Un échec ou une pagination interrompue ne certifie pas une période complète. Une vérification est datée, pas une synchronisation permanente. Le coach reçoit uniquement la synthèse, sans GPS ni fichier brut, et les activités sans débrief restent comptées.

Validation : **124 tests Python et 28 tests JavaScript**. Recette navigateur isolée : préparation depuis un bilan sans analyse, création d’une proposition, examen, acceptation et mise à jour du calendrier fictif ; import paginé de 25 activités, persistance de couverture et affichage à 390 px sans débordement horizontal. Les tests HTTP couvrent les nouveaux chemins et les en-têtes de protection. Une lecture réelle des huit semaines a réussi sans modifier le programme accepté ni les reçus Garmin. Ces vérifications ne constituent pas un audit de sécurité du futur hébergement.

### Accès HTTPS privé et PWA : préparation du déploiement

#### Accès personnel sur iPhone avec Tailscale Serve

Le serveur reste lié à `127.0.0.1`. Guedin Run peut accepter une adresse HTTPS de Tailscale Serve et un seul compte Tailscale autorisé. Toutes les pages et API à cette adresse vérifient l'identité fournie par Serve, l'hôte et le protocole. Les écritures exigent en plus l'origine exacte de la page. Les requêtes Funnel sont refusées. Sans les deux réglages, seul l'accès local direct fonctionne. Garder le port 8766 sur la boucle locale et réserver l'accès réseau à ses appareils de confiance. [Identité Tailscale Serve et frontière de confiance](https://tailscale.com/docs/features/tailscale-serve#identity-headers).

Sous Windows, le serveur accepte une file d'attente adaptée au chargement simultané des scripts via Serve. Une file trop petite pouvait provoquer des erreurs 502 à l'ouverture et laisser l'interface sur la démonstration. Après mise à jour, relancer le serveur et recharger la page ou rouvrir l'app web sur l'iPhone.

1. Installer Tailscale sur [Windows](https://tailscale.com/docs/install/windows) et [iPhone](https://tailscale.com/docs/install/ios), puis connecter les deux appareils avec le même compte personnel. Depuis PowerShell, lire le nom DNS de ce PC et l'identité exacte du compte connecté :

   ```powershell
   $tailscaleExe = 'C:\Program Files\Tailscale\tailscale.exe'
   $tailnetStatus = & $tailscaleExe status --json | ConvertFrom-Json
   'https://' + $tailnetStatus.Self.DNSName.TrimEnd('.')
   $tailnetStatus.User.($tailnetStatus.Self.UserID.ToString()).LoginName
   ```

2. Dans le fichier `.env` privé, ajouter `GUEDIN_TAILSCALE_ORIGIN` avec cette adresse, sans barre finale, et `GUEDIN_TAILSCALE_LOGIN` avec l'identifiant affiché. Relancer `run-app.cmd`.
3. Dans PowerShell, vérifier les services existants avec `tailscale serve status` (utiliser `& $tailscaleExe` si le binaire n'est pas dans le PATH). Si la racine HTTPS du PC est libre, activer `& $tailscaleExe serve --bg --https=443 http://127.0.0.1:8766`. Suivre le lien d'autorisation HTTPS si Tailscale le demande. Les noms DNS des certificats apparaissent dans les journaux publics de certificats. Vérifier que l'adresse est indiquée comme accessible dans le tailnet et que `tailscale funnel status` ne la publie pas. [Commande Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) · [Certificats HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates).
4. Avec Tailscale connecté sur l'iPhone, ouvrir l'adresse HTTPS dans Safari. Utiliser **Partager → Sur l'écran d'accueil → Ouvrir comme app web**. Vérifier l'affichage, l'ouverture d'une discussion et le microphone depuis l'icône installée. Pour la recette hors domicile, refaire le test en 4G/5G, Wi-Fi coupé. [Guide Apple](https://support.apple.com/guide/iphone/open-as-web-app-iphea86e5236/27/ios/27).

Le PC et le serveur Python doivent être actifs. Test ultérieur souhaité : réveiller le PC câblé depuis l'iPhone en 4G/5G au moyen d'une box ou d'un relais local compatible Wake-on-LAN, puis vérifier l'accès avec Windows verrouillé. Le démarrage automatique Windows et ce relais se configurent séparément. Pour désactiver cet accès privé, retirer le proxy avec `& $tailscaleExe serve --https=443 off`, vider les deux valeurs dans `.env`, puis relancer l'application.

#### Autres possibilités d’hébergement

`http.server` est un serveur de développement. Hors du scénario privé Serve ci-dessus, prévoir un serveur de production et une couche d’identité avant toute exposition distante. [Documentation Python](https://docs.python.org/3.13/library/http.server.html).

| Solution envisagée | Usage et contrainte |
|---|---|
| Tailscale Serve sur un PC ou serveur personnel | HTTPS réservé au réseau privé Tailscale, avec règles d’accès par utilisateurs/appareils. Le client Tailscale est nécessaire sur l’iPhone et la machine hôte doit rester disponible. Utiliser Serve, pas Funnel pour ce scénario privé. |
| Cloudflare Tunnel + Access sur `run.guedin.gay` | Accès dans Safari sans VPN, après authentification, avec une liste nominative de comptes autorisés. L’hôte peut être le PC, un serveur du groupe compatible ou un VPS ; sa disponibilité conditionne celle de l’application. |
| Hébergement Python ou conteneur sur serveur permanent | Permet de se passer du PC. Conserver une identité avec accès restreint et un stockage persistant pour SQLite, les sessions Garmin et les données sportives. Un hébergeur statique seul ne suffit pas au serveur Python. |

Sources : [Tailscale Serve et règles d’accès](https://tailscale.com/docs/features/tailscale-serve), [application protégée par Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/), [exemple de disque persistant Render](https://render.com/docs/disks).

Pour le domaine Guedin, l’architecture proposée est un serveur permanent et un Tunnel protégé par Access, avec refus par défaut, adresses explicitement autorisées et MFA via le fournisseur d’identité. L’origine doit rester inaccessible directement ; valider le jeton Access signé, sa signature, son audience, son émetteur et son expiration, ou activer la validation dans `cloudflared`. Ne pas faire confiance à un simple en-tête d’adresse email. Prévoir une révocation des accès et des rôles : propriétaire, contributeur autorisé aux actions coûteuses, consultation seule. [Politiques Access](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/), [validation des jetons](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/).

Avant mise en service : adapter précisément les hôtes/origines HTTPS autorisés ; authentifier toutes les pages, API et uploads ; conserver les secrets côté serveur ; limiter les appels payants et les imports par identité ; sauvegarder les bases avec SQLite backup et tester une restauration ; chiffrer les sauvegardes et protéger les jetons ; conserver des journaux d’accès sans contenus privés. Un seul processus applicatif est prévu tant que les verrous Garmin/OpenAI restent en mémoire ; plusieurs workers nécessiteraient des verrous partagés. Les cookies de session doivent être Secure, HttpOnly et SameSite lorsque des sessions applicatives seront introduites. Les données personnelles ne doivent pas être mises en cache par un CDN ou un service worker.

La version actuelle utilise un seul compte sportif : inviter une personne à cet espace partagerait les données de ce coureur. Des comptes Garmin distincts nécessiteraient une isolation des utilisateurs, données, historiques et secrets avant ouverture. Le manifeste PWA et l’icône existent ; l’ajout à l’écran d’accueil, l’authentification et le microphone devront être vérifiés sur un véritable iPhone Safari en HTTPS. [Installation d’une web app sur iPhone](https://support.apple.com/guide/iphone/open-as-web-app-iphea86e5236/27/ios/27).

## Actualiser les repères depuis Garmin — 2 novembre 2026

Dans **Profil → Vos repères de course**, **Actualiser mes repères depuis Garmin** lit les zones cardiaques et leurs références, le seuil cardiaque, l’allure au seuil, la VO₂ max course et la FC au repos récente. Un aperçu compare Garmin aux valeurs du profil ; **Appliquer les repères sélectionnés** enregistre uniquement les groupes cochés. Les valeurs déjà saisies personnellement restent décochées par défaut. Un repère vide ou précédemment importé peut être proposé coché. Fermer ou conserver le profil n’applique rien. Aucun réglage Garmin, entraînement ou calendrier n’est modifié et aucun appel OpenAI n’est effectué.

Le profil de zones `RUNNING` est prioritaire. À défaut, le profil général `DEFAULT` est explicitement identifié, sans affirmer son héritage par la course ; les zones vélo ne sont jamais substituées. La méthode et les références utilisées pour les zones sont conservées, même si elles diffèrent des valeurs personnelles retenues. Les bornes hautes sont dérivées de la borne basse suivante moins un bpm ; la dernière utilise le plafond explicite ou la FC max configurée, lorsqu’ils sont disponibles. Une donnée absente ou incohérente ne remplace pas la valeur existante.

L’allure au seuil est convertie depuis le champ brut `speed` de `latestLactateThreshold` avec **secondes/km = 100 / speed** (ce champ particulier est une vitesse en m/s divisée par dix). La conversion ne s’applique pas aux vitesses d’activité. Les dates du seuil cardiaque et de l’allure sont lues séparément. La FC au repos utilise la médiane arrondie des journées disponibles sur sept jours lorsque trois journées au moins existent ; sinon, la dernière journée disponible est identifiée comme telle. Les dates des repères inconnues restent vides : la date de récupération n’est pas présentée comme date de mesure.

Les aperçus sont limités à vingt dans `.local/athlete.sqlite3`, sans réponse biométrique brute ni identifiant Garmin. Un aperçu expire après trente minutes et ne peut plus remplacer un profil modifié depuis sa lecture. L’application est atomique, validée et idempotente ; elle ne relit pas Garmin. Les lectures partagent le verrou des imports d’activités et transferts d’entraînements. Les repères appliqués et leur provenance sont disponibles dans le contexte du coach ; modifier manuellement un repère retire son reçu d’import actif sans toucher aux autres repères.

Validation : **115 tests Python et 24 tests JavaScript** ; parcours navigateur sur stockage fictif séparé, conservation des valeurs personnelles non sélectionnées, persistance et affichage à 390 px sans débordement horizontal. La lecture réelle des six groupes a également réussi depuis le bouton, sans application au profil personnel. Références : [endpoints du connecteur](https://github.com/cyberjunky/python-garminconnect/blob/master/docs/API_ENDPOINTS.md), [conversion du seuil](https://github.com/arpanghosh8453/garmin-grafana/pull/120).

## Dictée des questions et repères du coureur — 2 novembre 2026

La question **« Que voulez-vous approfondir ? »** possède son propre bouton **Dicter ma question d’analyse**. Le bilan hebdomadaire propose aussi la dictée de sa question. Le parcours vocal existant permet d’enregistrer ou d’importer un audio, de demander sa transcription, de la corriger puis de l’insérer dans le champ choisi. Le ressenti et la question restent deux brouillons distincts ; la dictée n’enregistre pas le formulaire et ne déclenche aucune analyse. Les questions restent limitées à 1 200 caractères.

Dans **Profil → Compléter mes repères** (ou **Modifier mon profil sportif**), les références facultatives comprennent désormais la FC maximale, la FC au repos habituelle, la FC au seuil lactique, leur origine et leur date, le capteur habituel, ainsi que la méthode et les bornes des zones cardiaques de course. Le formulaire réunit aussi l’allure au seuil existante, l’allure facile habituelle, la VO₂ max, la VMA et la référence 10 km avec sa date et ses conditions. Les nouvelles données personnelles sont laissées vides, sans estimation par l’âge ni copie du pic d’une activité. Les anciens champs restent conservés.

Le contexte partagé avec le coach contient les références et leur provenance. L’analyse d’une activité reçoit en plus les rapports calculés localement à la FC maximale déclarée, au seuil déclaré et à la réserve cardiaque lorsque les valeurs nécessaires sont connues. Ces rapports restent distincts et une valeur inconnue reste nulle. Un pic dépassant la référence est signalé ; il ne remplace pas cette référence. La FC moyenne ne permet pas de déduire le temps passé dans les zones ni de qualifier seule une séance d’EF. Le cadrage `post-activity-v4` tient compte des estimations, de la méthode de zones, du capteur et du ressenti. Les modifications du profil ne relancent aucune analyse automatiquement.

Validation : **105 tests Python et 20 tests JavaScript**, dont validation des valeurs et relations cardiaques, persistance et retour arrière après erreur, transmission des références au fournisseur d’analyse, calculs distincts et routage des dictées sans écraser le ressenti. Le parcours navigateur est contrôlé sur une base fictive séparée ; aucune valeur de test n’est ajoutée au profil personnel. La capture et la transcription sur un véritable iPhone Safari restent à vérifier avec l’accès HTTPS.

Référence : [réglage des zones et méthodes sur la Forerunner 955](https://www8.garmin.com/manuals/webhelp/GUID-9D99A9D4-467A-4F1A-A0EA-023184FEA3DD/EN-GB/GUID-30C91919-943C-44E9-8048-901AC0881AEA.html).

## Débrief facultatif, analyse après activité et bilan hebdomadaire — 2 novembre 2026

Sur le port **8766**, les nouvelles activités importées sont repérées dans un encart du calendrier et de l’onglet Activités. Les activités déjà présentes lors de l’installation servent de référence initiale et ne deviennent pas toutes de nouvelles notifications. L’utilisateur peut ouvrir un débrief facultatif ou garder directement la sortie sans analyse. Ce choix ne retire jamais l’activité de l’historique ni du bilan hebdomadaire. Les imports d’historique de plus de quatorze jours n’ajoutent pas de nouvelles sollicitations.

La fiche d’activité réunit le résultat, un ressenti facultatif, le microphone avec transcription relue, une question facultative sur l’angle souhaité et deux actions distinctes : **Enregistrer sans analyse** ou **Demander l’analyse du coach**. L’ouverture de la fiche, l’import et l’enregistrement du ressenti ne génèrent aucune analyse. La transcription n’envoie pas le texte au coach : elle revient au brouillon avec la question conservée. Les mêmes actions restent disponibles plus tard pour une activité passée.

L’analyse demandée utilise le profil sportif, l’objectif, les mémoires confirmées, le résumé et le ressenti, les tours Garmin disponibles et des statistiques bornées des séries. Le programme est comparé uniquement si l’association a été confirmée. Les allures et les écarts entre moyennes de tours sont calculés localement. Les moyennes de tours ne prouvent pas une régularité instantanée ni une récupération suffisante. Il n’y a pas d’alignement automatique certifié des tours sur les fractions prévues. Les coordonnées GPS, le FIT, les séries brutes et la section santé du profil restent hors de ce contexte. Le cadrage spécifique est dans `docs/ACTIVITY_ANALYSIS_PROMPT.md`, version actuelle `post-activity-v4` ; le modèle existant reste inchangé.

Les analyses sont conservées dans `.local/analyses.sqlite3`, avec leur question, modèle, consommation et copie du contexte utilisé. Une modification du ressenti, des données ou du contexte signale les analyses antérieures comme à réexaminer, sans les réécrire ni relancer une génération. Les résultats API déjà reçus passent par le journal de reprise du coach : une nouvelle tentative avec le même identifiant ne refacture pas une réponse déjà reçue. Un résultat tronqué n’est pas publié comme analyse complète. Une interruption réseau avant réception peut rester ambiguë et n’est pas relancée automatiquement.

**En discuter avec le coach** ouvre une discussion liée à l’analyse. Le lien est persistant après rechargement et un bandeau rappelle le sujet. Le coach retrouve l’interprétation enregistrée et les données courantes ; aucune analyse ne devient silencieusement une mesure ou une mémoire durable. Une demande d’adaptation du programme conserve le parcours d’aperçu et d’acceptation existant.

Le bilan hebdomadaire inclut toutes les activités locales de la période, y compris les footings EF sans note et sans analyse individuelle, indépendamment du choix de débrief. Les totaux sont calculés côté serveur et séparés par sport ; les valeurs entièrement absentes restent inconnues. Une limite de 200 activités bloque explicitement une génération trop volumineuse au lieu de présenter un bilan partiel comme exhaustif. Une semaine en cours est identifiée comme provisoire. L’import récent de dix activités ne prouve pas l’exhaustivité de toute une semaine Garmin. Une absence d’association ne prouve pas qu’une séance a été manquée.

Validation : **99 tests Python et 16 tests JavaScript** ; essais OpenAI réels sur base fictive séparée, avec analyse ciblée, bilan incluant un footing sans débrief, reprise du même identifiant sans nouvelle génération, persistance et discussion liée ; contrôle visuel à 390 px sans débordement horizontal. Aucun résultat fictif ni analyse personnelle automatique n’a été ajouté à la base utilisateur. Le microphone et l’installation sur un véritable iPhone Safari restent à vérifier lors de l’accès HTTPS.

Prochaine étape : rendre plus direct le passage du bilan à une proposition de semaine ou d’adaptation contextualisée, toujours validée par l’utilisateur, puis préparer l’accès PWA privé sur iPhone.

## Transfert Garmin et calendrier prévu/réalisé — 2 novembre 2026

Les séances de **course acceptées** du calendrier disposent de « Examiner et envoyer à Garmin ». L’aperçu montre le nom Garmin, chaque durée ou distance et les cibles réellement converties. La confirmation crée l’entraînement, le relit dans Connect, compare chaque étape et demande son transfert à l’unique Forerunner 955. Aucune création ni demande de transfert n’a lieu à l’ouverture de la page ou à l’acceptation d’un programme. Ce parcours est indépendant d’OpenAI et ne consomme pas de tokens.

La conversion conserve les fractions par temps ou distance et ajoute la récupération uniquement entre répétitions. Les nouveaux entraînements regroupent les répétitions dans des boucles Garmin natives (`RepeatGroupDTO`). Une boucle avec récupération utilise `skipLastRestStep=true` : 3 × 10 min comprend deux récupérations de 2 min, jamais une troisième avant le retour au calme (59 min avec 15 min d’échauffement et 10 min de retour au calme). Les blocs par distance et leurs cibles sont conservés. Le contrôle de relecture vérifie aussi le nombre d’itérations, les étapes internes et l’omission de la dernière récupération. La limite locale est de 50 éléments enregistrés, boucles et étapes internes comprises. Les reçus existants continuent avec leur format et leur empreinte d’origine ; une séance déjà envoyée n’est pas recréée pour changer sa présentation. Les allures explicites en min:sec/km sont converties en m/s dans le bon ordre ; les valeurs/plages en bpm et zones cardio explicites sont prises en charge. Une consigne qualitative reste textuelle, sans alerte chiffrée ; une cible chiffrée ambiguë ou restant à définir bloque l’envoi. Aucun FIT n’est construit localement : Garmin fournit le FIT à sa montre depuis la séance JSON enregistrée. Le transfert ajoute la séance à la bibliothèque, avec la date dans son nom ; il ne planifie pas une seconde copie dans le calendrier Garmin Connect.

Le journal privé `.local/garmin-integration.sqlite3` conserve les étapes du transfert. Une séance inchangée n’est ni recréée ni renvoyée après succès. Une création à réponse perdue est rapprochée du nom stable dans la bibliothèque puis vérifiée. Une création introuvable après résultat incertain et un transfert incertain ne sont pas relancés automatiquement. Un changement de calendrier pendant l’opération bloque le transfert de l’ancienne séance. Les versions antérieures dans Connect ou sur la montre ne sont jamais supprimées silencieusement. Le statut « Transfert demandé » reste distinct de « Reçue sur la montre », qui vient exclusivement du bouton de confirmation utilisateur.

Le calendrier affiche séparément les blocs et l’intention du coach, puis les résultats Garmin réellement importés à la même date. Une activité sans plan reste visible. Le rapprochement est confirmé par l’utilisateur entre une activité et une séance du même sport le même jour ; il est unique et réversible. La copie du programme associé est conservée même si le plan évolue. L’absence de résultat importé ne prouve pas qu’une séance a été manquée. La semaine passée reste consultable, en plus des deux semaines de préparation. Ce premier historique visuel est limité à la semaine passée ; les anciennes activités restent dans le stockage privé et l’onglet Activités.

« Importer les dernières activités » lance un import en arrière-plan des dix plus récentes, avec progression persistée et protection contre les opérations Garmin concurrentes. Les ressources déjà importées sont réutilisées ; les résumés des trois plus récentes sont actualisés sans retélécharger leurs séries. Les écritures réussies restent disponibles en cas d’échec. Les imports plus larges et les actualisations détaillées restent possibles avec `import-garmin.cmd`. La fiche de résultat donne accès au ressenti et à la séance associée ; sa demande d’analyse peut transmettre au coach le contenu prévu et son intention, sans prétendre disposer déjà de l’analyse des séries détaillées.

Validation : **86 tests Python et 11 tests JavaScript**, parcours navigateur sur base isolée (aperçu, envoi simulé, association et rechargement), affichage à 390 px sans débordement horizontal, import réel de dix activités sans erreur, authentification et relecture réelle de l’ancienne séance TEST conformes. Les identifiants de cibles ont été confirmés auprès de Garmin. L’utilisateur a confirmé le 2 novembre 2026 la réception de sa séance structurée sur la Forerunner 955 ; le reçu est déjà marqué « Reçue ». Cette séance conserve son ancien format développé. Le format compact en boucles est testé automatiquement et visible dans l’aperçu des prochaines séances ; son affichage sur la montre reste à vérifier lors d’un prochain nouvel envoi. Aucune séance déjà présente n’a été modifiée ou renvoyée pour cette amélioration.

## Intégration des programmes — contrat v3 et reprise après échec

La consolidation du 1er novembre traite les blocages répétés observés dans une même discussion : durée recopiée dans le titre, tentative de correction privée du brouillon initial, jours de repos encodés comme séances vides et disponibilité contournée par un sport mal classé.

Le contrat API demande un `name` qualitatif et des blocs structurés. L’application construit les titres quantifiés, les totaux, le résumé et le nombre de séances depuis les données des séances ; ces informations ne sont plus produites en double par le modèle. Un libellé « 40 min » devant des blocs de 50 min peut être harmonisé, sans modifier les blocs, avec une note explicite avant acceptation. Une durée totale explicitement demandée par l’utilisateur n’est pas résolue par ce simple changement de nom. Une contradiction sur les répétitions, unités ou cibles reste bloquante. Une cible vide représente une absence de cible chiffrée, sans invention d’allure.

Le schéma transmis à OpenAI limite les dates aux deux semaines accessibles et aux dates présentes/futures. Les branches de sport contraignent les courses aux jours autorisés et les autres sports à leurs jours explicitement réservés. Les blocs ne peuvent pas être vides. Les jours de repos sont omis des entraînements ; d’anciens placeholders sans contenu peuvent être retirés sans créer de bloc fictif. Le connecteur de génération émet actuellement course, vélo ou escalade ; les anciennes données `other` restent lisibles.

Les exclusions explicites reconnues dans les messages utilisateur (par exemple « hormis jeudi et vendredi », « vendredi off »), la fréquence déclarée et le jour d’escalade sont vérifiés côté serveur. Ces règles sont attachées à la proposition et contrôlées de nouveau à l’acceptation. Elles sont extraites localement des derniers messages de cette discussion, sur 14 jours maximum, sans ajout silencieux à la mémoire commune. Les autres contraintes en langage naturel restent à interpréter avec le coach. Un titre et une catégorie de course ne peuvent pas contourner ces contrôles en déclarant `sport=other`.

La mise en forme d’une proposition peut retirer une course d’un jour explicitement exclu et replacer un autre sport au jour déclaré. Elle conserve les blocs des séances retenues, ne réduit pas arbitrairement leur contenu pour atteindre un nombre de séances et expose chaque changement avant décision. Une semaine restant contradictoire est bloquée. Le raisonnement affiché après une correction de placement est reconstruit depuis les séances retenues pour ne pas présenter un second calendrier contradictoire.

`coach_attempts` conserve dans la base privée la proposition reçue, les erreurs localisées, les normalisations et la consommation de chaque réponse API. La correction automatique reçoit le candidat complet et toutes les erreurs, avec appel de fonction imposé, au lieu d’un simple message « séance incohérente ». Une seule correction automatique est tentée. Un résultat incomplet n’est jamais appliqué.

Le bouton **Reprendre cette proposition** continue dans la discussion d’origine. Une réponse déjà reçue peut être réutilisée après un échec d’enregistrement local, et un brouillon devenu exploitable avec les contrôles actuels peut être repris sans nouvelle génération API. Les résultats sont liés à l’identifiant de requête et au contexte pour éviter les doublons. Un délai réseau dépassé avant réception reste un cas ambigu : le serveur ne peut pas garantir que le fournisseur n’a rien facturé.

La semaine demandée a été reprise en proposition, sans remplacer le calendrier accepté : quatre courses, aucune jeudi/vendredi, escalade vendredi, mardi 3 × 10 min avec total 59 min. Son acceptation, sa relecture, une seconde acceptation idempotente et un redémarrage ont été vérifiés sur une copie isolée de la base réelle. La dernière reprise a réutilisé le brouillon conservé sans appel API. Le journal privé de vérification est `.local/recovered-week-integration-validation.json`.

Validation actuelle : **61 tests Python et 11 tests JavaScript**, plus test réel du nouveau schéma sur une séance fictive de trois minutes. Les données privées et la clé restent hors des fichiers servis par le navigateur.

## Coach connecté à OpenAI et mémoire sportive

```powershell
.\run-app.cmd
```

Ouvrir [le coach connecté](http://127.0.0.1:8766/#coach), puis garder le terminal ouvert. Le serveur de développement écoute uniquement sur `127.0.0.1:8766`. L’ancien aperçu statique sur 8765 conserve le parcours de démonstration.

Le coach utilise l’API Responses avec le **profil sportif, l’objectif, les informations explicitement confirmées et les résumés Garmin importés**. L’onglet Profil permet de corriger ces données ; l’onglet Activités affiche les vrais résumés locaux et permet d’enregistrer un ressenti. Les données sont transmises à OpenAI avec le message, uniquement à l’envoi. Les identifiants Garmin, les coordonnées GPS, les FIT, les séries brutes et la section santé de `.local/profile.json` ne sont pas inclus automatiquement. Le profil sportif est initialisé une seule fois depuis une sélection de champs du fichier local ; les modifications de l’interface sont ensuite enregistrées indépendamment.

La clé `OPENAI_API_KEY` est chargée côté serveur depuis `.env` ou l’environnement et ne passe jamais au navigateur. Le modèle actif est `gpt-6.1-terra`, avec `OPENAI_COACH_REASONING_EFFORT=low`. Les premiers essais utilisaient `gpt-4.1-mini` ; les reçus historiques restent inchangés.

Les nouvelles discussions et leurs contextes sont conservés dans `.local/coach-personal.sqlite3`, hors Git. Les anciens essais fictifs restent dans `.local/coach.sqlite3` et ne sont pas mêlés au nouveau contexte. Le profil, l’objectif, les mémoires confirmées et les ressentis sont conservés dans `.local/athlete.sqlite3`. Le fichier de profil initial et la base Garmin ne sont pas modifiés par ces écritures.

Le contexte commun est reconstruit à chaque envoi : au maximum 20 résumés Garmin, 30 informations confirmées et les notes de ces activités, plus les 8 derniers échanges de la discussion ouverte. Les informations temporaires ont une date de fin et sont exclues après expiration. Les messages ne deviennent jamais silencieusement des faits durables : « Garder une information en mémoire » ouvre un formulaire à confirmer. Les mémoires peuvent être corrigées ou retirées. Une suppression du contexte futur n’efface pas les messages et reçus historiques.

« Voir le contexte transmis » permet d’inspecter les données actuelles. « Contexte utilisé pour cette réponse » affiche le contexte sauvegardé avec une réponse donnée, même si le profil a changé depuis. Les résumés comportent des unités et dates d’import, et conservent les valeurs absentes ainsi que la distinction durée chronométrée/écoulée/en mouvement. L’actualisation des données Garmin continue de passer par `import-garmin.cmd` ; cette étape ne lance pas de synchronisation Garmin.

Chaque réponse ou proposition est limitée à 6 500 tokens, chaque message à 6 000 caractères. Aucun appel OpenAI n’est effectué à l’ouverture d’une page, à l’enregistrement du profil ou d’un ressenti, ni à l’acceptation d’un planning. L’historique complet reste consultable sans pagination dans cette version. Le modèle converse, analyse les résumés disponibles et prépare des propositions de planning ; le transfert Garmin des courses acceptées est disponible après aperçu et confirmation.

Un échec API conserve le brouillon et n’enregistre pas de réponse fictive. Le serveur évite un second appel pour un message déjà terminé avec le même identifiant. Une seule génération est exécutée à la fois. Il n’existe pas de relance automatique après erreur ; un délai réseau dépassé peut avoir consommé des tokens sans résultat récupéré. Les appels utilisent `store: false`, ce qui désactive le stockage de l’objet Response ; cela ne supprime pas les autres règles de conservation OpenAI. Voir [la gestion du contexte](https://developers.openai.com/api/docs/guides/conversation-state).

Le bouton « Voir le parcours de démonstration » donne accès aux anciennes réponses prédéfinies. Le calendrier personnel utilise uniquement des semaines réellement validées. Le serveur est destiné au développement local, sans authentification utilisateur ni déploiement public. Les fichiers servis restent limités à `web/` ; les routes API refusent les mutations provenant d’autres origines.

### Coach running, cohérence et programme commenté

Le cadrage complet du coach se trouve dans [docs/COACH_SYSTEM_PROMPT.md](docs/COACH_SYSTEM_PROMPT.md), version `running-coach-v3` (le cadrage pédagogique reste développé). Il remplace la limite générale de 120 mots : longueur adaptée à la question, explications développées pour un programme, intention de semaine, intérêt des séances, lien avec la course, récupération et adaptations. Le modèle texte configuré reste inchangé. Redémarrer le serveur après modification du prompt.

L’exemple fourni par l’utilisateur sert de référence de présentation et de profondeur, pas de source de nouvelles mesures personnelles. Le coach doit distinguer les faits disponibles, les hypothèses et les informations manquantes. Le seuil et l’allure spécifique 10 km restent distincts ; aucune allure précise n’est inventée en l’absence de référence.

Le contrat sépare `duration_seconds` ou `distance_meters` pour UNE répétition, `repetitions` pour leur nombre, et `recovery_seconds` entre fractions. Le serveur contrôle titres, libellés, cibles et totaux. Ainsi « 3 × 10 min » avec dix répétitions est refusé ; 15 min + 3 × 10 min + 2 × 2 min + 10 min totalise 59 min. Une première proposition incohérente peut faire l’objet d’une seule tentative de correction par le modèle ; les tokens des deux appels réussis sont comptabilisés ensemble. Si la contradiction persiste, aucune proposition n’est enregistrée.

La présentation utilise une intention de semaine, un bandeau de sept jours et un tableau Jour / Séance / Contenu, puis les justifications du coach. Le détail de chaque séance présente son intérêt, les blocs, les récupérations et le calcul du total. Les réponses rendent un sous-ensemble Markdown avec échappement systématique du texte. Les blocs par distance conservent leur prescription : les estimations sont signalées par ≈, et l’absence d’allure ne devient jamais une durée de zéro.

Les anciennes séances incohérentes sont signalées et exclues des totaux de synthèse. Le programme accepté n’est pas remplacé à l’installation de ces contrôles. Une proposition de correction technique de la semaine du 2 novembre a été préparée séparément, avec sauvegarde SQLite préalable dans `.local/backups/`. Elle rectifie la répétition signalée et les titres de durée, laisse les cibles à confirmer et attend encore acceptation ; elle ne valide pas la pertinence sportive du programme.

Le test réel du nouveau contrat, sur données fictives imposées, a produit 59 minutes pour la séance 3 × 10 min et 6 000 m de travail pour la séance 2 × 3 km. Son résultat privé est dans `.local/coach-quality-evaluation.json`. Les régressions vérifient également les anciennes propositions invalides, la tentative de correction bornée, les unités exclusives, les estimations manquantes et l’affichage personnel à l’ouverture directe d’un onglet. Tests : `python -m unittest discover -s tests` et `node --test tests/*.test.cjs`.

### Messages vocaux et ressentis dictés

Le bouton microphone du coach ouvre un véritable enregistreur : démarrer, arrêter, écouter, puis **Transcrire avec OpenAI**. La transcription est modifiable ; **Utiliser cette transcription** l’insère dans le brouillon, sans envoyer de message. Appuyer ensuite sur Envoyer. Le formulaire de ressenti d’une activité dispose aussi de « Dicter mon ressenti » ; le texte doit encore être enregistré sur cette activité.

L’enregistrement est limité à trois minutes et les fichiers à 8 Mo. L’import audio offre une alternative au microphone. Le navigateur choisit un format compatible (MP4 en priorité, puis WebM) ; les formats du serveur incluent aussi M4A, WAV, MP3, OGG et FLAC. Les pistes du microphone sont arrêtées à la fermeture, à la fin de l’enregistrement et quand la page passe en arrière-plan. Un refus de permission ou une erreur réseau laisse une explication et une possibilité de réessayer.

Le modèle facultatif `OPENAI_TRANSCRIPTION_MODEL` vaut `gpt-transcribe` par défaut, d’après la [documentation officielle de transcription](https://developers.openai.com/api/docs/guides/speech-to-text). Il utilise la même clé OpenAI. L’audio est envoyé uniquement à la transcription ; il ne passe pas dans les réponses du coach. Le serveur ne conserve aucun fichier audio. Les trente dernières transcriptions réussies sont gardées en mémoire du processus pour éviter de refacturer un même envoi réessayé avec son identifiant. Ce cache disparaît à l’arrêt du serveur ; aucune relance automatique après une interruption ambiguë.

Sur Safari iPhone, le micro nécessite une page en **HTTPS** et la permission microphone. `http://127.0.0.1:8766` fonctionne uniquement sur l’ordinateur qui lance le serveur : ce prototype n’est pas encore un accès mobile déployé. La [contrainte de contexte sécurisé](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia) s’appliquera au déploiement. La sélection MP4 et le responsive ont été vérifiés ; la capture sur un véritable iPhone reste à essayer.

### Planning proposé puis accepté

Le calendrier personnel montre cette semaine et la suivante, calculées à partir de la date de Paris côté serveur. Le week-end, l’invitation prépare la suivante. Aucune semaine n’est préremplie avec les séances fictives de la maquette.

Dans le coach, demander de préparer une semaine ou d’adapter une disponibilité. L’outil `propose_week` utilise un [schéma de fonction strict](https://developers.openai.com/api/docs/guides/function-calling) ; le serveur valide de nouveau dates, types, blocs et durées. Le coach reçoit le calendrier accepté et les deux propositions encore valides les plus récentes, en plus de la mémoire sportive. Il doit demander les informations manquantes avant de personnaliser l’entraînement.

« Examiner avant de décider » affiche le motif, l’avant/après et chaque séance structurée. La durée totale inclut les récupérations entre répétitions : 3 × 10 min avec 2 min de récupération entre fractions correspond à 34 minutes. **Accepter** remplace uniquement les séances futures de la semaine concernée, conserve les jours passés et actualise directement le calendrier et l’accueil. Les jours sans séance proposée restent sans séance. **Refuser** conserve le calendrier. Aucun de ces choix ne transfère une séance à Garmin. Les blocs sont prescrits en durée ou en distance. Les durées exactes sont calculées depuis les blocs ; une estimation de durée pour un bloc par distance nécessite une allure explicite. Le transfert Garmin est décrit dans la section ci-dessus ; aucune génération FIT locale n’est nécessaire à ce parcours.

Les propositions, décisions, versions et séances acceptées sont persistées dans `.local/coach-personal.sqlite3`, avec les conversations. La réponse du coach et sa proposition sont enregistrées dans une même transaction. Un changement de contexte, de calendrier ou le passage d’une date rend une ancienne proposition obsolète. Les décisions répétées sont idempotentes. L’historique reste local, même quand les semaines sortent de la fenêtre affichée.

Validation : transcription réelle d’une phrase française synthétique et déplacement réel proposé par l’API sur un profil fictif séparé ; 37 tests Python et 11 tests JavaScript couvrent notamment les décisions, conflits de versions, durées, reprises sans doublon, limites audio et libération du microphone. Exécuter les tests JavaScript avec `node --test tests/voice-lifecycle.test.cjs`.

Vérification hors réseau : les tests `tests/test_coach_service.py` couvrent persistance après réouverture de la base, séparation des discussions, reprise d’un message terminé sans double appel, échec sans faux historique, contexte borné et protection HTTP des fichiers privés/origines.

Les tests `tests/test_athlete_context.py` vérifient la sélection des champs transmis, les unités et valeurs absentes, l’expiration/correction/retrait des mémoires, les conflits de versions du profil et l’association d’un ressenti à un véritable identifiant importé. Un test réel avec OpenAI a retrouvé l’objectif, les trois résumés importés et une information de test dans deux discussions distinctes. L’information et le ressenti utilisés pour la vérification ont été retirés du contexte courant ensuite. Les données détaillées des activités et les données médicales du profil n’ont pas été envoyées.

## Ouvrir la maquette interactive

Depuis PowerShell dans le dossier du projet :

```powershell
.\preview-ui.cmd
```

Ouvrir ensuite [la maquette locale](http://127.0.0.1:8765). Garder le terminal ouvert ; `Ctrl+C` arrête le serveur. Le lanceur utilise le Python déjà installé dans `.venv` et fonctionne sans changer la politique PowerShell. Si le port 8765 est déjà occupé par cet aperçu, réutiliser l’onglet existant.

Cette première version propose cinq vues : accueil, semaine, coach IA, activités et profil. Essayer les adaptations acceptées/refusées, le détail d’une séance, la confirmation d’envoi simulée, les filtres d’activités, le débrief avec transcription simulée et l’objectif modifiable.

Le nom **Guedin Run** et l’identité visuelle reprennent les choix de la dernière révision. Les données d’activité, les séances et les réponses du coach sont des exemples. Le microphone, OpenAI et Garmin ne sont pas connectés à l’interface. Les essais sont conservés dans le navigateur ; le profil permet de les réinitialiser. Le calendrier suit la date locale de votre appareil. La maquette ne constitue pas un plan d’entraînement.

Les sources sont dans `web/` (HTML, CSS, JavaScript sans compilation). Le serveur est limité à ce dossier et à la machine locale : `.env` et `.local` ne sont pas servis. Les polices sont chargées depuis Google Fonts, avec polices de repli. Le manifeste prépare la PWA ; l’installation et le microphone sur iPhone Safari restent à tester lors de l’intégration. Ce lien local n’est pas accessible depuis un autre appareil.

### Deuxième version de la maquette

Le calendrier suit désormais la date locale : semaine en cours et suivante uniquement, invitation de préparation le week-end, discussion avec le coach puis validation explicite d’un exemple. Les couleurs distinguent EF, seuil, allure spécifique, VO₂ max et autres sports. Les exemples de séances affichent les blocs, allures, récupérations et durées totales. Les types supplémentaires sont consultables via « Explorer les types de séance ».

L’objectif inclut distance, dénivelé estimé et terrain. Le profil sportif est modifiable (fréquence, volume, ancienneté, VO₂ max, seuil et référence 10 km). La conversation possède un parcours vocal simulé avec transcription révisable avant envoi. Ces ajouts restent locaux, sans microphone réel ni API OpenAI/Garmin. Les anciennes notes et préférences locales sont conservées lors de la mise à jour.

### Parcours approfondis

La conversation de démonstration permet de proposer un déplacement prédéfini, d’en voir les dates avant et après, puis d’accepter ou de refuser. Le changement accepté est limité à la semaine concernée. Les fiches d’exemple présentent l’association prévu/réalisé, l’activité libre ou inconnue et une analyse illustrative. Il est possible de modifier les consignes des blocs, visualiser une confirmation de transfert et simuler les statuts Garmin Connect, montre et échec. Le profil permet de conserver des contextes temporaires ou durables en local.

Ces parcours sont des simulations : le coach n’interprète pas les demandes librement, les valeurs de blocs sont en texte libre et leur total n’est pas recalculé ; aucune modification réelle n’est envoyée à Garmin. L’association des activités, le suivi des plans et la mémoire du coach devront être construits lors de l’intégration. Les essais locaux peuvent être supprimés depuis le profil.

## Prototype de connexion Garmin

Validation du 31 octobre 2026 : connexion reussie, Forerunner 955 identifiee, transfert d une seance TEST valide par l utilisateur. Import detaille de trois activites reussi : 10 914 echantillons, 27 ressources et fichiers FIT originaux conserves. Second import sans doublons. Le parcours MFA est prevu mais n a pas ete sollicite lors de ces essais.

Le projet et ses choix sont decrits dans [CAHIER_DES_CHARGES.md](CAHIER_DES_CHARGES.md).

Ce prototype utilise le connecteur non officiel `python-garminconnect` pour se connecter, lister les appareils et lire trois activites recentes. Il ne cree, ne modifie et n envoie aucun entrainement.

## Configuration

Le fichier `.env` a la racine contient `GARMIN_USERNAME` (adresse du compte Garmin), `GARMIN_PASSWORD` et `GARMIN_API_KEY`. Le prototype utilise les deux premieres variables. La cle Personal est reservee a la future connexion officielle en lecture. Les variables deja definies dans le processus ont priorite sur le fichier. Les valeurs contenant `#` ou des espaces peuvent etre placees entre guillemets.

Les secrets et donnees locales sont exclus de Git par `.gitignore`. Ne pas partager `.env` ni `.local`, qui contient des jetons de session sensibles et un rapport prive. Le rapport minimal contient uniquement les modeles d appareils et les types, distances et durees des activites.

## Installation

Python 3.12 ou plus est requis. Avec uv disponible :

```powershell
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PWD '.runtime'
$env:UV_CACHE_DIR = Join-Path $PWD '.cache\uv'
.\.tools\uv\uv.exe venv --python 3.13 .venv
.\.tools\uv\uv.exe pip install --python .venv\Scripts\python.exe -r requirements.txt
```

Les dependances exactes de l installation validee sont conservees dans `requirements.lock.txt` lorsqu il est genere. Pour reproduire cette installation, remplacer `requirements.txt` par ce fichier dans la commande d installation.

## Execution

```powershell
.\run-garmin.cmd
```

Si Garmin demande une double authentification, ouvrir un terminal dans le projet puis lancer :

```powershell
.\run-garmin.cmd --interactive
```

Le lanceur `.cmd` fonctionne depuis PowerShell sans modifier sa politique d execution des scripts. Le lanceur `.ps1` reste disponible sur les systemes qui autorisent les scripts PowerShell.

Le code est saisi de facon masquee dans le terminal et n est pas enregistre dans `.env`. Les sessions suivantes reutilisent les jetons locaux. Le connecteur tente leur renouvellement automatique et peut utiliser les identifiants déjà configurés si Garmin rejette la session. L’application et `run-garmin.cmd` partagent cette connexion. Si un code MFA est demandé, utilisez `--interactive` dans un terminal. Ne pas multiplier les tentatives si Garmin limite les connexions.

Le serveur doit avoir accès à Internet : un processus lancé avec les connexions sortantes interdites ne peut pas joindre Garmin, même avec des identifiants valides. Le connecteur peut alors présenter l’échec comme une session non validée. Le 4 novembre 2026, ce cas a été confirmé par une erreur réseau Windows 10013, suivie d’une connexion en lecture seule réussie depuis un processus disposant de l’accès réseau. Le jeton d’accès a été renouvelé sans changer le mot de passe. Six tests de connexion vérifient les identifiants disponibles avec une session enregistrée, le mode jetons seuls, la configuration absente, le MFA et l’absence de boucle supplémentaire après une erreur réseau.

Le serveur réserve désormais son port de manière exclusive, avec `SO_EXCLUSIVEADDRUSE` sous Windows : une seconde instance échoue au démarrage au lieu de laisser un ancien serveur répondre silencieusement. Validation : 50 tests Garmin réussis, dont le refus d’un second serveur sur le même port. Après arrêt des anciennes instances et lancement avec accès réseau, l’import depuis l’application s’est terminé le 4 novembre à 22 h 50 (Paris) : dix activités examinées, une nouvelle, zéro erreur. Aucun entraînement n’a été créé ou envoyé.

Codes de sortie : 0 reussite ; 2 configuration incomplete ; 3 MFA requis ; 4 limite Garmin ; 5 authentification refusee ; 6 connexion indisponible ; 7 autre erreur ; 130 interruption. Un ancien rapport peut subsister apres un echec : seul le code de sortie 0 confirme la reussite du lancement courant.

## Suite

## Import détaillé des résultats

Depuis PowerShell, importer les trois dernières activités :

```powershell
.\import-garmin.cmd
```

Le stockage privé se trouve dans `.local/activities.sqlite3`. Chaque activité conserve son résumé, les séries temporelles, les tours, les splits, les étapes d entraînement, les zones cardio et puissance, la météo et le fichier original FIT (archive ZIP ou FIT binaire selon Garmin). Les réponses vides restent vides ; une ressource absente est distinguée d une erreur de téléchargement.

Les données comportent potentiellement des coordonnées GPS précises. La base, les exports et les rapports restent dans `.local`, exclu de Git. Ils ne sont pas transmis à OpenAI par ces scripts.

Les séries sont indexées par activité et position d échantillon ; les noms des métriques sont résolus à partir des descripteurs Garmin, jamais de positions fixes. Les unités et réponses brutes sont conservées. Les durées chronométrée, écoulée et en mouvement restent distinctes. Les valeurs absentes restent nulles ou absentes, sans remplacement par zéro. Les séries observées sont déjà exprimées en mètres, secondes et mètres par seconde : ne pas leur appliquer aveuglément le champ `unit.factor`.

Les trois activités testées fournissent 453, 7 420 et 3 041 échantillons, correspondant dans chaque cas au total annoncé par Garmin. La limite demandée est 100 000 points ; une autre activité peut être sous-échantillonnée. Le fichier FIT original est conservé pour permettre une analyse ultérieure à sa résolution d origine ; son décodage n est pas encore implémenté.

Chaque import produit un export JSON privé par activité dans `.local/exports`, contenant les ressources avec leurs états et dates de récupération ainsi que les échantillons nommés. Le contenu binaire FIT reste dans SQLite. La base conserve les ressources téléchargées avec succès ; `--refresh` les actualise sans effacer la dernière version en cas d erreur. Un échec transitoire est retenté au prochain lancement. Une ressource indisponible (404) est retentée avec `--refresh`. Pour une activité qui vient de finir et dont Garmin traite encore les données, utiliser `--refresh` ultérieurement.

Commandes complémentaires :

```powershell
# Importer les 30 dernières activités (liste paginée)
.\import-garmin.cmd --limit 30

# Actualiser les trois dernières, par exemple après traitement Garmin
.\import-garmin.cmd --limit 3 --refresh

# Consulter les métriques disponibles, sans connexion réseau
.\import-garmin.cmd --inventory

# Importer une activité précise (remplacer 123456789 par son identifiant Garmin)
.\import-garmin.cmd --activity-id 123456789

# Régénérer son export JSON depuis la base, sans connexion réseau
.\import-garmin.cmd --export-id 123456789

# Si une double authentification est demandée
.\import-garmin.cmd --interactive
```

Le script ne modifie aucune activité sur Garmin. Un nouvel import sans `--refresh` consulte la liste et réutilise les ressources en cache. Il ne crée aucune nouvelle ligne pour une activité déjà connue. En cas de limite Garmin ou de refus d authentification, il s arrête et garde les ressources déjà enregistrées. Une mise à jour locale d une activité conserve un seul jeu de séries, sans concaténer les échantillons.

Tests hors connexion :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Sept tests vérifient la pagination, les doublons, les valeurs manquantes, le remplacement des séries lors d une actualisation, la conservation après erreur, l arrêt sur limitation Garmin et l export structuré.

### Test d envoi du 31 octobre 2026

Le script distinct `garmin_test_workout.py` prepare `TEST APP 3 MIN 31-10` : echauffement 60 s, bloc libre 60 s, retour au calme 60 s, sans cible. Creation et relecture dans Connect reussies ; demande de transfert acceptee a 23:34:37, heure de Paris. L utilisateur indique que le test a bien fonctionne : transfert valide cote utilisateur.

Sans option, le script affiche uniquement la seance. L option `--send` cree et envoie ce test. Le recu prive `.local/test-workout-receipt.json` permet de reutiliser la seance et bloque un nouvel envoi apres un succes deja enregistre. Ne pas supprimer ce recu pour relancer le test sans verifier Connect. La presence dans Connect et l acceptation de la demande de transfert ne prouvent pas encore la reception sur la montre.

Prochaines fonctions : affiner la maquette après retour utilisateur, relier le journal de ressenti aux activités importées et l’interface au serveur, puis intégrer la conversation OpenAI et les analyses. Le script `garmin_probe.py` reste en lecture seule ; le test d envoi est dans `garmin_test_workout.py`.

Sources : [connecteur](https://github.com/cyberjunky/python-garminconnect), [exemple de connexion](https://github.com/cyberjunky/python-garminconnect/blob/master/example.py).
