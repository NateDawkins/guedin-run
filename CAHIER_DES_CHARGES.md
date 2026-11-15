# Cahier des charges de l’application sportive Garmin avec coach IA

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

## Nommage des nouveaux exports Garmin — 3 novembre 2026

Les entraînements exportés adoptent un nom court composé du type et de la date JJ/MM : EF, SL, SEUIL, AS (AS10/AS21/AS42 uniquement si la distance est explicite), VO2, REC ou CAP. Exemple : `SEUIL 05/11`. Le nom est consultable avant envoi. Les versions d’un même type le même jour ajoutent v2, v3… en conservant au maximum quinze caractères. La description garde la date complète, le titre et l’identité stable utilisée pour éviter les doublons.

Le nouveau format conserve les boucles de répétition, les cibles et les contrôles de relecture. Les anciens reçus reprennent leur nom et empreinte antérieurs, sans renommer ni réexpédier une séance déjà envoyée. Un nom court en conflit avec une autre séance Garmin impose de corriger ce conflit avant transfert. Aucun entraînement réel n’est envoyé pour valider ce changement de nom.

## Modèle retenu — 3 novembre 2026

Sur demande utilisateur, le coach texte passe de `gpt-4.1-mini` à **GPT-6.1 Terra (`gpt-6.1-terra`)**, avec raisonnement faible (`reasoning.effort=low`). Le même réglage s’applique aux conversations, analyses et propositions de planning via l’API Responses. Les plafonds, contrôles d’intégration et acceptations utilisateur sont conservés. La transcription reste sur `gpt-transcribe`. Les anciennes réponses et analyses ne sont pas réécrites ; les exemples ci-dessous décrivent les étapes historiques. Les appels de validation du nouveau modèle utilisent un profil fictif et un stockage séparé.

## Bilan vers programme, historique et accès privé — 2 novembre 2026

- Les bilans proposent la préparation de la semaine suivante ou l’adaptation du programme courant. Une analyse IA préalable reste facultative. La discussion est liée durablement à la semaine source et à sa cible, avec brouillon modifiable, réalisé complet, notes, repères actuels et historique de huit semaines. La proposition reste à examiner et accepter ; les jours passés et la fenêtre de deux semaines restent protégés. Une cible expirée impose de reprendre le parcours.
- L’import récent est complété par un import par période : une semaine ou huit semaines depuis l’interface, avec dates contrôlées, pagination jusqu’à une page vide, limite de 1 000 activités et détection d’une pagination incohérente. Le travail utilise le verrou Garmin existant, persiste sa progression et garde les données reçues en cas d’échec. Les résumés seuls sont actualisés pour l’historique ; les séries et FIT restent distincts.
- La synthèse de huit semaines distingue course et autres sports, volumes, nombres d’activités, notes présentes, semaines provisoires et couverture datée. Toutes les activités locales de la période sont incluses, au-delà des vingt résumés récents. Une période non vérifiée n’est pas présentée comme exhaustive et une absence d’import n’est pas interprétée comme du repos. Aucun gain de forme ou diagnostic n’est déduit automatiquement du volume.
- L’accès distant doit être réservé au propriétaire et aux personnes explicitement autorisées. HTTPS protège le transport ; une authentification avec refus par défaut et une liste nominative protègent l’accès. Privilégier MFA, sessions révocables, rôles, contrôle de toutes les API, quotas d’appels et stockage des secrets côté serveur. Une simple URL difficile à deviner ou une protection du seul écran d’accueil ne suffit pas.
- Options étudiées : Tailscale Serve pour un réseau privé, Tunnel + Cloudflare Access pour un sous-domaine Guedin sans VPN, serveur permanent ou hébergement Python avec stockage persistant pour l’indépendance du PC. Le serveur de développement reste local ; aucun tunnel ni domaine n’est configuré ici. La migration vers un serveur de production, l’identité, les origines HTTPS et la restauration des sauvegardes sont des prérequis du déploiement.
- Le périmètre actuel est un seul espace sportif. Les invités autorisés partageraient cet espace ; un véritable fonctionnement avec plusieurs coureurs exigera une isolation des données et des secrets par utilisateur. Les essais d’installation PWA, d’authentification et de microphone sur iPhone restent à réaliser en HTTPS. Les options et sources sont détaillées dans README.md.

Validation de cette étape : 124 tests Python, 28 tests JavaScript, parcours navigateur complet sur base isolée, contrôle mobile à 390 px et import réel des huit semaines réussi. Programme accepté et reçus Garmin conservés. Aucun accès distant ni appel OpenAI réel n’a été déclenché pour ces essais.

## Actualisation des repères depuis Garmin — 2 novembre 2026

Le profil dispose d’un bouton **Actualiser mes repères depuis Garmin**, suivi d’un aperçu comparant les références courantes à celles reçues. L’utilisateur sélectionne les groupes à appliquer localement. Une saisie personnelle existante est décochée par défaut ; les champs vides ou issus d’un précédent import sont proposés pour actualisation. Annuler conserve le profil. L’application au profil met le contexte du coach à jour sans demander d’analyse ni modifier un calendrier ou un réglage Garmin.

Périmètre récupéré : FC max configurée, zones cardiaques et méthode, FC au seuil, allure au seuil, VO₂ max course, FC au repos récente. Le profil `RUNNING` est prioritaire ; un repli sur `DEFAULT` est clairement général, avec héritage par la course non vérifié. Les références ayant servi aux zones sont conservées séparément des références personnelles. Les bornes hautes sont dérivées des bornes basses suivantes, et le plafond de Z5 n’est renseigné que si un plafond ou une FC max configurée est disponible. Les données absentes, ambiguës ou incohérentes sont conservées comme inconnues, sans substitution par le vélo ou une formule d’âge.

Les dates de mesure connues et de récupération sont distinctes, y compris les dates indépendantes de FC au seuil et d’allure. La conversion du champ brut de vitesse de `latestLactateThreshold` est bornée et testée : 100 / valeur brute donne les secondes par kilomètre. La FC au repos utilise une médiane arrondie des journées disponibles sur sept jours si au moins trois existent ; avec moins de journées, la dernière valeur disponible est indiquée avec ce recul limité. La valeur de repos utilisée dans les paramètres des zones ne remplace pas cette tendance.

La récupération est une lecture explicite, sérialisée avec les autres opérations Garmin. L’aperçu est sauvegardé localement pour trente minutes et lié à la révision du profil. L’application est atomique et idempotente, sans nouvel appel réseau ; une modification concurrente impose une nouvelle lecture. Les reçus actifs sont transmis au coach et sont retirés pour le seul repère modifié manuellement. Aucun identifiant de compte ni réponse biométrique brute n’est conservé dans ce parcours. Validation : 115 tests Python et 24 tests JavaScript, plus vérification navigateur sur base fictive et affichage mobile à 390 px.

## Complément : questions vocales et références physiologiques — 2 novembre 2026

- La question facultative d’analyse individuelle dispose d’une dictée dédiée, séparée de celle du ressenti. La question du bilan hebdomadaire dispose du même parcours : enregistrement ou import audio, transcription demandée explicitement, correction puis insertion dans le bon champ. Le retour conserve les autres brouillons ; il n’enregistre ni n’envoie la demande. Limite des questions : 1 200 caractères.
- Le profil sportif permet de renseigner la FC maximale de référence, la FC au repos habituelle et la FC au seuil lactique en bpm, avec l’origine et la date de chaque repère. Les références restent facultatives et modifiables. Un pic d’activité, une estimation Garmin et un test mesuré ont des provenances distinctes ; aucune FC maximale n’est déduite automatiquement de l’âge ni d’une activité.
- Les zones cardiaques sont spécifiques à la course : méthode (% FC max, % réserve, % seuil ou bornes personnalisées), bornes Z1 à Z5 en bpm, origine et date. Des zones partielles sont possibles si leurs deux bornes sont connues. Les bornes sont validées dans l’ordre, sans chevauchement hors frontière commune. Aucune méthode ni zone générique n’est imposée.
- Le capteur cardiaque habituel (poignet, ceinture, brassard ou variable) donne un contexte de mesure, sans affirmer qu’il a servi pour chaque activité. Les allures au seuil et facile, la VO₂ max et la VMA, ainsi que la date et les conditions de la référence 10 km complètent les repères. Les valeurs inconnues restent vides, et les anciennes données du profil sont conservées.
- La mémoire commune transmet ces références et leurs origines au coach. L’analyse individuelle reçoit les pourcentages calculés par rapport aux références déclarées lorsque celles-ci sont disponibles, avec distinction entre FC max, réserve cardiaque et seuil. Un maximum observé supérieur à la référence déclenche un signal de cohérence, sans modifier le profil. La FC moyenne ne prouve ni un temps dans les zones ni une intensité physiologique uniforme. L’interprétation doit croiser séances prévues et réalisées, allures, ressenti, conditions, limites des capteurs et ancienneté des repères. La FC max seule ne permet pas de juger si une séance est adaptée.
- Le cadrage d’analyse passe à `post-activity-v4`. L’enregistrement du profil n’appelle pas OpenAI ; les analyses déjà sauvegardées restent consultables et peuvent être signalées comme à réexaminer après une modification de contexte, sans régénération automatique.
- Validation : 105 tests Python et 20 tests JavaScript, plus parcours sur stockage fictif séparé ; aucune valeur personnelle supposée n’est enregistrée. Le microphone sur iPhone Safari sera confirmé lors des essais sur appareil via HTTPS.

Référence de fonctionnement des zones : [manuel Forerunner 955](https://www8.garmin.com/manuals/webhelp/GUID-9D99A9D4-467A-4F1A-A0EA-023184FEA3DD/EN-GB/GUID-30C91919-943C-44E9-8048-901AC0881AEA.html).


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


Projet personnel validé le 31 octobre 2026. Application web de suivi sportif, d’abord pour la course à pied puis extensible au multisport, avec direction artistique futuriste et cyberpunk, conversation IA, création de séances et analyse après effort. Montre : Garmin Forerunner 955. Toutes les idées ci-dessous sont conservées. Le connecteur non officiel est retenu pour le premier essai d’envoi ; aucune demande Business n’est une condition de démarrage.

Les choix de fonctionnement du coach IA et de la PWA ont été précisés le 1er novembre 2026. L’utilisateur a ensuite autorisé la première maquette interactive, réalisée dans `web/`. La direction visuelle et les parcours attendent maintenant son retour.

# Expérience validée

## Consolidation de l’intégration coach → programme après les échecs de reprise

- Les durées et quantités affichées ont une source unique : les blocs. L’API demande un nom qualitatif ; l’application calcule les titres de fractions, totaux et résumé de semaine. Un titre redondant peut être harmonisé avec une note de vérification, sans modifier les blocs. Une demande utilisateur explicite de durée totale et une vraie contradiction de répétitions ne sont pas masquées par un renommage.
- Les dates et sports autorisés sont encadrés dans le schéma transmis à l’API : deux semaines accessibles, aucune date passée, aucune course sur un jour explicitement exclu, autres sports placés selon les déclarations disponibles. Les jours de repos ne sont pas des entraînements vides. Une cible absente reste sans cible chiffrée.
- Les disponibilités explicites récentes de la discussion et la fréquence déclarée sont contrôlées avant proposition puis à l’acceptation. Ces informations restent attachées au programme, sans devenir automatiquement des mémoires communes durables. Une sortie de course ne peut pas se faire passer pour un autre sport.
- La préparation du brouillon peut retirer une course d’un jour exclu ou replacer un autre sport au jour explicitement déclaré, avec un relevé de changements. Elle ne choisit pas arbitrairement des séances à supprimer pour diminuer la fréquence et ne change pas les quantités des blocs conservés. L’acceptation utilisateur reste obligatoire.
- Les tentatives sont conservées dans le stockage privé avec candidat original, erreurs localisées par séance, vérifications et usage. La correction reçoit le brouillon entier et toutes les erreurs. Une réponse terminée peut être reprise après un échec local sans regénération ; un brouillon devenu valide peut être réutilisé sans nouvel appel API. Les reprises et acceptations sont protégées contre les doublons.
- Une action « Reprendre cette proposition » est disponible sur les anciens échecs. Le calendrier accepté n’est pas effacé par l’échec d’une nouvelle proposition. Les brouillons invalides restent consultables pour audit et ne peuvent pas être acceptés comme programmes valides.
- La dernière demande a été récupérée dans une proposition consolidée. L’acceptation du programme réel a été vérifiée sur copie isolée de la base, avec persistance après redémarrage et seconde acceptation idempotente. La base utilisateur reste au calendrier précédemment accepté jusqu’à sa décision.
- Validation de cette consolidation : 61 tests Python, 11 tests JavaScript, tests API réels dont le nouveau schéma sur une séance fictive de trois minutes. Le prompt porte la version `running-coach-v3` ; le modèle configuré reste inchangé.

## Refonte du coach et du calendrier après essai utilisateur

- Le coach est explicitement spécialisé dans la course à pied : préparation des objectifs, bilan des activités disponibles, phase de préparation, justification des séances et adaptations. Le prompt général est conservé dans `docs/COACH_SYSTEM_PROMPT.md`. La limite systématique de 120 mots est retirée ; les explications hebdomadaires sont développées et les réponses simples restent directes. Le plafond de sortie passe à 6 500 tokens ; le modèle texte configuré est conservé.
- La référence utilisateur fixe le niveau de présentation et de pédagogie attendu : intention de semaine, bandeau des sept jours, tableau Jour / Séance / Contenu, puis explications des séances clés et place dans la préparation. Ses chiffres historiques ne sont pas importés comme nouveaux faits du profil.
- Les propositions comprennent l’intention, l’objectif hebdomadaire, la justification, le lien avec la suite et les adaptations possibles. Chaque séance comporte son intérêt et ses consignes. Les réponses peuvent utiliser titres, listes et tableaux Markdown, rendus avec échappement du contenu.
- La cohérence des titres, libellés, répétitions, récupérations, cibles et durées est contrôlée côté serveur. Régression vérifiée : « 3 × 10 min » avec dix répétitions est refusé. Avec 15 min d’échauffement, trois fractions de 10 min, deux récupérations de 2 min et 10 min de retour au calme, le total affiché est 59 min.
- Le contrat distingue durée d’une répétition, distance d’une répétition et nombre de répétitions. Les séances par distance, dont 2 × 3 km, sont désormais prises en charge. Les estimations de durée nécessitent une allure explicite et sont signalées ; les temps et distances partiels ne sont pas présentés comme des totaux exacts.
- Une seule tentative de correction par le modèle est autorisée après un rejet de cohérence ; ses consommations sont comptabilisées. Une seconde proposition invalide reste bloquée. Les anciennes séances incohérentes sont signalées, mais le calendrier accepté n’est pas remplacé automatiquement.
- Une correction technique du programme concerné est disponible à examiner, avec sauvegarde préalable. Elle corrige les erreurs identifiées sans valider l’ensemble de la programmation sportive ni envoyer de séance à Garmin.
- Le test API sur un profil fictif a validé répétitions, total de 59 min, distance de 6 km et explications développées. Les tests automatisés comprennent les contrôles de cohérence, les estimations, la tentative de correction bornée, le rendu sécurisé et le chargement des onglets ouverts directement.

## Avancement du 1er novembre 2026 — vocal et calendrier persistants

- Le coach personnel propose désormais des semaines via un outil structuré. Le calendrier reçoit les séances seulement après acceptation explicite dans l’interface ; le refus le conserve. Le motif, l’avant/après et les blocs détaillés sont consultables avant décision.
- La fenêtre de préparation reste limitée à la semaine courante et la suivante, avec invitation à préparer la suivante le week-end. Les semaines personnelles commencent vides ; les anciens exemples de la maquette ne constituent pas le planning de l’utilisateur.
- Les séances validées alimentent le calendrier et l’accueil. Elles conservent le sport, le type de course et sa couleur, les durées en secondes, les répétitions, les récupérations entre fractions et les cibles textuelles. Les durées sont recalculées côté serveur. Les jours passés sont conservés lors d’une adaptation ; les propositions ne peuvent pas en ajouter ni les modifier. Les blocs par distance ont ensuite été intégrés dans la refonte décrite ci-dessus ; l’éditeur manuel et la conversion FIT restent à relier.
- Les propositions, leurs décisions et les semaines validées sont conservées dans le stockage privé des conversations. Une réponse et sa proposition sont enregistrées ensemble. Une proposition devenue obsolète après un changement de contexte, de calendrier ou de date ne peut plus être acceptée ; demander une nouvelle proposition. Les deux propositions valides les plus récentes sont incluses dans le contexte, afin de pouvoir en discuter avant acceptation.
- Le microphone du coach fonctionne réellement : enregistrement local, arrêt, écoute, transcription OpenAI, correction puis insertion dans le brouillon. Aucun message n’est envoyé sans l’action Envoyer. Même parcours pour dicter un ressenti avant son enregistrement sur l’activité.
- L’enregistrement est limité à trois minutes ; les fichiers audio à 8 Mo. Une alternative permet d’importer un fichier. Le refus de permission et les erreurs sont expliqués. Les pistes sont libérées à l’arrêt, à la fermeture et au passage en arrière-plan ; aucun fichier audio n’est conservé sur le serveur.
- Le modèle de transcription est configurable par `OPENAI_TRANSCRIPTION_MODEL`, avec `gpt-transcribe` par défaut, selon la [documentation officielle OpenAI](https://developers.openai.com/api/docs/guides/speech-to-text). Le coach texte conserve le modèle déjà testé, `gpt-4.1-mini`. Plafond initial par réponse/proposition : 3 200 tokens, porté ensuite à 6 500 tokens ; message utilisateur : 6 000 caractères. Le ressenti reste limité à 2 000 caractères.
- Tests : transcription réelle réussie sur une phrase française synthétique ; proposition réelle de déplacement d’une séance de trois minutes sur un profil fictif et un stockage séparé. Les essais ne créent aucune séance dans le calendrier personnel. Les tests automatisés couvrent acceptation/refus, persistance, conflits, répétitions/récupérations, reprises, limites et libération du microphone.

Cette étape reste un prototype local sur `127.0.0.1:8766`, sans authentification publique. Le micro sur Safari iPhone nécessitera un accès HTTPS déployé et une permission utilisateur ; la capture sur appareil réel reste à valider. L’envoi des séances depuis ce calendrier à Garmin et les analyses détaillées prévu/réalisé restent les étapes suivantes. Aucun suivi pendant l’effort n’est ajouté.

## État du prototype au 31 octobre 2026

- Connexion réelle au compte Garmin réussie avec les identifiants locaux.
- Un appareil identifié : Forerunner 955.
- Trois activités récentes lues avec succès.
- Import détaillé validé sur trois activités : 27 ressources et 10 914 échantillons (453, 7 420 et 3 041), stockés dans `.local/activities.sqlite3`. Les compteurs correspondent aux totaux annoncés par Garmin pour ces activités.
- Résumés, tours, splits, étapes, zones cardio et puissance, météo et FIT originaux récupérés. Les ressources peuvent être vides selon le sport et les capteurs ; les données manquantes restent explicites.
- Séries temporelles nommées selon les descripteurs Garmin, unités et données brutes conservées. Les FIT restent archivés sans décodage pour l instant. Exports JSON locaux disponibles dans `.local/exports`.
- Relance réelle de l import sans nouveau téléchargement des ressources ni doublons. Sept tests hors connexion passent, dont reprise après erreur, pagination et actualisation sans perte des données précédentes.
- Deuxième lancement réussi avec réutilisation des jetons enregistrés.
- Syntaxe Python vérifiée ; dépendances installées et versions figées dans `requirements.lock.txt`.
- Séance `TEST APP 3 MIN 31-10` créée et relue dans Garmin Connect. Demande de transfert vers la Forerunner 955 acceptée le 31 octobre 2026 à 23 h 34 min 37 s, heure de Paris. L’utilisateur indique que le test a bien fonctionné : transfert vers la montre validé côté utilisateur.
- Test de trois minutes : une minute d’échauffement, une minute libre, une minute de retour au calme, sans cible d’allure ni de fréquence cardiaque.
- La clé Personal n’a pas été testée ; le prototype utilise la connexion non officielle.
- Le parcours de saisie MFA est prévu mais n’a pas été sollicité pendant les essais réels.

Le script est `garmin_probe.py` et se lance sous PowerShell avec `.\run-garmin.cmd`, sans modifier la politique d’exécution des scripts PowerShell. Les instructions se trouvent dans `README.md`. Il partage avec l’application la connexion de `garmin_session.py` : réutilisation et rafraîchissement des jetons, identifiants disponibles pour la reconnexion si nécessaire, code MFA saisi uniquement dans un terminal interactif. Le serveur doit pouvoir joindre Garmin sur Internet ; un échec de validation de session ne prouve pas que les identifiants sont incorrects. Aucune boucle supplémentaire de reconnexion ne doit être ajoutée en cas d’erreur réseau ou de limitation Garmin.

1. Discuter dans l’application de ses objectifs, disponibilités et contraintes.
2. Préparer une séance structurée : échauffement, blocs, répétitions, récupérations, retour au calme, durées ou distances et cibles adaptées.
3. Visualiser et modifier la séance, puis valider son envoi.
4. Retrouver la séance dans Garmin Connect et sur la montre si la connexion retenue le permet.
5. Effectuer la séance avec la montre. Le site ne fournit pas de suivi en direct pendant l’effort.
6. Récupérer le résultat après enregistrement et synchronisation.
7. Ajouter un débrief personnel et comparer le prévu, le réalisé et le ressenti.
8. Utiliser cet historique pour discuter de la progression et préparer les prochaines séances.

# Fonctions à conserver

La cible finale est une application web PWA avec une interface graphique. Les scripts actuels valident les connexions et le stockage ; ils ne constituent pas le parcours final de l’utilisateur.

La première partie du profil utilisateur, l’objectif de course et les préférences de fonctionnement du coach et de l’interface ont été recueillis. Les réponses personnelles et préférences sont conservées dans `.local/profile.json`, hors Git, notamment pour isoler le contexte de santé. Les disponibilités détaillées et les autres éléments inconnus du profil restent à préciser. Aucune conclusion médicale ni validation de faisabilité sportive n’est déduite de ce recueil.

Le coach IA est le nom retenu pour l’assistant. Sa fonction centrale est de construire et d’adapter un plan vers les objectifs de l’utilisateur en tenant compte de son niveau, de ses activités antérieures, de ses retours et de ses contraintes.

| Fonction | Comportement attendu |
| --- | --- |
| Tableau de bord | Priorité mobile : séance du jour ou prochaine séance, progression vers l’objectif, accès rapide au coach et au débrief, état de synchronisation. Composition laissée au jugement de conception. |
| Historique sportif | Activités, détail des tours et courbes selon les données effectivement disponibles. |
| Conversation contextualisée | Coach IA fondé sur un LLM OpenAI via API, avec accès au profil, objectifs, activités, fichiers, séances et notes pertinentes ; mémoire persistante conservée dans l’application. Réponses courtes par défaut et approfondissement à la demande. |
| Objectifs de course | Définir une course, sa date, sa distance, son terrain et dénivelé si pertinents, et une intention : terminer, viser un temps ou progresser. Définir un objectif principal et, si nécessaire, des objectifs secondaires. |
| Profil sportif | Historique disponible, expérience, volume et fréquence habituels, références récentes et disponibilités. Demander les éléments manquants sans inventer le niveau de l’utilisateur. |
| Plan vers un objectif | Construire une progression cohérente à l’échelle des semaines, puis des séances détaillées reliées à l’objectif. Tenir compte du temps restant et de la faisabilité à discuter avec l’utilisateur. |
| Éditeur de séances | Aperçu lisible, modification des blocs et validation avant envoi. |
| Journal après séance | Message vocal privilégié, accompagné de suggestions de thèmes pour raconter son ressenti. Note écrite possible en alternative ; aucun questionnaire obligatoire. |
| Comparaison | Mise en regard du prévu, du réalisé et du ressenti, avec explications des écarts. |
| Analyse après activité | Fiche de l’activité avec comparaison prévu/réalisé lorsque le lien est disponible, synthèse du coach, points à approfondir, pistes pour la suite et accès à une discussion liée à l’activité. Signaler les données manquantes et distinguer analyse réelle et exemple ; aucune adaptation automatique. |
| Planning adaptable | Planning d’activités préparé chaque semaine vers l’objectif, révisable selon les disponibilités et retours. Le coach propose les adaptations et l’utilisateur les accepte ou les refuse ; aucune modification automatique du plan. |
| Progression contextualisée | Comparaison de séances similaires, en tenant compte du terrain et des conditions disponibles. |
| Contexte personnel | Contraintes, blessures déclarées, sommeil subjectif, fatigue et événements que la montre ne connaît pas. |
| Extension multisport | Architecture compatible avec d’autres sports ; course à pied prioritaire pour la première version. |

Les informations déclarées et les données mesurées restent distinguées. Un ressenti de douleur est du contexte pour la conversation, pas un diagnostic automatique.

## Conversation et mémoire du coach IA

L’expérience de référence est le projet course utilisé jusque-là dans ChatGPT : plusieurs discussions réunissent fichiers d’activités, ressentis, objectifs et contraintes ; l’utilisateur demande ensuite la préparation de la semaine suivante. La PWA doit réunir cette continuité de suivi et les actions Garmin dans une interface interactive.

Le coach IA repose sur un LLM OpenAI accessible via API ; le modèle exact et son intégration restent à sélectionner. Le contexte utile aux échanges est constitué par les données de l’application : profil, objectifs, historique importé, fichiers ajoutés, comptes rendus, contraintes datées, plans validés et échanges précédents. Il est récupéré de façon pertinente à chaque demande pour éviter à l’utilisateur de tout répéter. Les données détaillées restent disponibles pour approfondir une analyse.

La mémoire applicative doit permettre de retrouver l’origine d’une information, de la corriger et de distinguer les faits déclarés, les mesures et les interprétations du coach. Les contraintes temporaires conservent leur période de validité. Les réponses sont courtes et orientées vers l’action par défaut ; l’utilisateur peut demander les explications, comparaisons ou détails complémentaires.

Les échanges de l’ancien projet ChatGPT ne sont pas déjà importés dans cette application. Une éventuelle reprise de cet historique reste une option à définir ; elle ne doit pas être supposée automatique.

## Planning hebdomadaire et validation

Le coach prépare le planning de la semaine suivante à partir de l’objectif, de la progression envisagée, des activités réellement effectuées et des contraintes à jour. Le choix de jours fixes ou de séances à placer librement n’est pas encore précisé. Une nouvelle contrainte ou un résultat peut conduire à proposer une révision, que l’utilisateur peut accepter ou refuser. Tant qu’elle n’est pas acceptée, le plan validé et les séances Garmin restent inchangés.

### Retour sur la maquette : préparation et lisibilité du calendrier

- Détecter le jour courant dans le fuseau local et, le samedi ou le dimanche, proposer de préparer ou revoir la semaine suivante dans une discussion avec le coach IA. L’indication doit tenir compte d’une semaine suivante déjà préparée ; elle ne doit pas générer ni modifier le planning automatiquement.
- Privilégier un horizon court : la semaine en cours et éventuellement la suivante, soit deux semaines préparées au maximum. Les activités passées et l’historique des plans restent consultables ; cette limite concerne la préparation de semaines futures, pas l’historique. La règle exacte lorsque la semaine suivante est déjà validée reste à préciser avec l’utilisateur.
- Différencier visuellement les sports et les types de séance de course : endurance fondamentale (EF), seuil, allure spécifique et VO₂ max. Prévoir également un état pour les séances dont le type n’est pas renseigné. Associer à la couleur un libellé ou symbole lisible pour ne pas dépendre uniquement de la perception des couleurs.
- Depuis l’invitation du calendrier, ouvrir une discussion contextualisée pour faire le point sur les séances effectuées, les contraintes et le prochain objectif. Toute proposition de planning ou de modification attend l’acceptation de l’utilisateur.

### Détail structuré d’une séance prévue

Au toucher d’une séance dans le calendrier, afficher son contenu réel dans un aperçu sportif précis et lisible sur mobile. Employer les termes usuels de l’entraînement : **échauffement**, **corps de séance**, **répétitions**, **récupération** et **retour au calme**, selon les blocs effectivement prévus. L’aperçu indique le type et l’objectif de la séance, sa durée ou distance totale prévue, puis chaque étape dans l’ordre : durée ou distance, nombre de répétitions et cible pertinente (par exemple allure, zone de fréquence cardiaque ou effort libre). Pour un bloc répété, distinguer le temps de travail et la récupération entre répétitions, avec leurs cibles lorsqu’elles sont définies. Les cibles non précisées restent explicitement absentes ; ne pas inventer de valeurs.

Exemple purement illustratif, à ne pas interpréter comme une prescription personnalisée : échauffement avec durée et allure définies ; puis **3 × 10 minutes au seuil**, par exemple à **4 min 30 s/km**, avec récupération entre répétitions dont la durée et l’intensité sont précisées si elles sont connues ; enfin **10 minutes de retour au calme**, avec allure ou consigne de récupération si elle est définie. Le contenu affiché doit correspondre à la séance préparée et à l’aperçu avant validation et éventuel transfert Garmin. Prévoir la modification des blocs et la validation par l’utilisateur avant l’envoi.

La deuxième maquette présente cette structure sur des exemples EF, seuil, allure spécifique et VO₂ max, avec durée totale et récupérations.

### Objectif et profil modifiables

Compléter l’édition d’un objectif de course avec la distance et le dénivelé positif estimé, en plus du nom, de la date et du temps visé. Prévoir les valeurs inconnues ou approximatives, ainsi que le profil ou terrain de la course quand il est renseigné. Les données modifiées doivent être reprises de manière cohérente dans les vues concernées et dans le contexte du coach.

Prévoir un espace de profil sportif modifiable : fréquence et volume habituels, ancienneté de pratique, références et valeurs utiles comme la VO₂ max et l’allure au seuil. Ces champs sont facultatifs, avec unités, date et provenance lorsque disponibles ; distinguer les valeurs saisies des mesures importées et ne pas inventer de données manquantes. L’utilisateur peut corriger ou supprimer ses informations.

## Débrief vocal

Après une activité, proposer l’enregistrement d’un message vocal libre avec quelques idées de sujets : sensations, effort, sommeil, chaleur, fatigue, plaisir ou gêne. Ces suggestions aident à parler sans imposer une liste de réponses. Le message est transmis au traitement IA pour enrichir le contexte de la bonne activité.

Le parcours doit prévoir une transcription consultable et corrigeable avant validation du débrief, afin de vérifier notamment les chiffres et les symptômes reconnus. Les faits extraits d’un message ne deviennent pas silencieusement des informations durables du profil. La technique de traitement audio et la durée de conservation de l’enregistrement restent à définir. L’alternative écrite est conservée.

La saisie vocale est également souhaitée directement dans la conversation avec le coach IA, pour poser une question ou donner une contrainte. Prévoir un enregistrement depuis l’interface, une transcription révisable et un envoi volontaire, avec une alternative écrite. L’utilisateur suggère Whisper ou une autre solution de transcription OpenAI ; le choix du modèle, les coûts, les formats audio, la conservation et les essais sur Safari iPhone restent à définir avant l’intégration. Le vocal actuel de la maquette est uniquement simulé et ne couvre pas encore la conversation.

## Contexte et adaptation du plan

Le journal après séance peut préciser l’effort perçu, les sensations, la chaleur ressentie, le sommeil de la veille, le stress, la fatigue, l’alimentation ou l’hydratation ressenties, ainsi qu’une gêne éventuelle. Une note libre suffit ; les champs structurés restent facultatifs. L’absence de note ne signifie pas que la séance s’est bien ou mal passée.

Distinguer trois portées de contexte : une note liée à une activité, un état temporaire avec sa période de validité (fatigue, déplacement, indisponibilité), et une information durable du profil. Une mauvaise nuit ponctuelle ne devient pas une contrainte permanente.

Le coach IA croise l’objectif, le niveau, l’historique réel et le contexte déclaré pour proposer les séances suivantes. Trois activités permettent de tester l’enrichissement du contexte ; elles ne constituent pas automatiquement un historique suffisant pour personnaliser tout un plan. L’import d’un historique plus large et la définition du profil précèdent cette personnalisation.

Un changement de disponibilités, une séance manquée, une fatigue déclarée, un nouvel objectif ou un résultat différent du prévu peut déclencher une proposition de modification du plan. Chaque proposition explique les raisons, les séances concernées et l’effet sur l’objectif. Conserver les versions du plan et les séances déjà réalisées. Les modifications des séances futures et leur remplacement éventuel dans Garmin sont validés par l’utilisateur ; éviter les doublons et ne pas modifier silencieusement ce qui a déjà été envoyé.

Exemples de recette : enregistrer un objectif de course et trois créneaux hebdomadaires ; produire un plan qui respecte ces créneaux et utilise l’historique ; ajouter une indisponibilité datée puis proposer une révision expliquée ; conserver l’ancien plan et les résultats ; rattacher une note de sommeil à la bonne séance sans la propager indéfiniment. Ces fonctions sont spécifiées, pas encore implémentées.

# Direction artistique et ergonomie

## Identité Guedin Run — révision du 1er novembre 2026

Le nom de la maquette devient **Guedin Run** ; l’orthographe de la famille est **Guedin**, sans accent. L’utilisateur souhaite rapprocher l’application de l’identité de son groupe et de [TCGuedin](https://tcg.guedin.gay/). La nouvelle direction artistique remplace la première piste Sillage : fond noir violacé, surfaces prune, doré chaud et crème, accents violets et roses, titres à empattements et chiffres sportifs lisibles. Les couleurs des types de séance restent différenciées.

La mascotte reprend la proposition illustrée appréciée par l’utilisateur : singe expressif avec lunettes, bandeau sportif, fauteuil doré et fanion violet/rose. Une planche de quatre poses représente le geste de propulsion des mains sur les roues. Un clic ou l’activation clavier de la mascotte déclenche un cycle court de 1,8 seconde ; la préférence système et le réglage de réduction des animations sont respectés. La mascotte participe au logo, à l’objectif d’accueil, au coach et au profil. Les visuels sont présents dans `web/assets/`, sans dépendance à un fichier temporaire.

La cible envisagée est un sous-domaine de `guedin.gay` ; le choix et la configuration de l’adresse restent à réaliser au moment de l’hébergement.

PWA conçue en priorité pour un iPhone utilisé avec Safari. L’interface doit être confortable au toucher et adaptée aux petites largeurs ; l’ordinateur reste un usage secondaire.

La première intention était sobre et sombre avec des touches néon et une influence cyberpunk discrète. Elle évolue maintenant vers l’identité Guedin Run décrite ci-dessus, avec des animations ponctuelles. La lisibilité des chiffres prime. L’accueil met en avant la séance du jour, la progression vers l’objectif et l’accès au coach, avec une composition laissée au jugement de conception. Prévoir des états vides, chargement, erreur et données manquantes aussi soignés que les écrans complets.

Aucune fonctionnalité hors connexion n’est demandée. Le périmètre ne comprend pas de consultation sportive hors ligne, de débrief hors ligne ni de synchronisation différée hors ligne. Prévoir un état explicite de perte de connexion. Le statut de PWA reste un objectif produit ; les mécanismes techniques et les essais sur iPhone seront définis lors de la réalisation.

## Première maquette interactive — 1er novembre 2026

Nom de travail : **Sillage**, à valider. Direction retenue pour cette exploration : charbon légèrement vert, blanc cassé, accents citron vert pour la course et violet pour le coach, typographie condensée pour les chiffres, trajectoire abstraite évoquant la course de nuit. Navigation à cinq entrées, en bas sur mobile et latérale sur ordinateur.

Retour utilisateur : cette première version est appréciée. La deuxième révision intègre les compléments demandés : calendrier limité à la semaine courante et suivante selon la date locale, invitation de préparation avec discussion puis validation, couleurs et libellés par type, séances structurées avec récupérations, objectif enrichi et profil sportif modifiable. Un parcours vocal simulé avec transcription révisable est disponible dans la conversation. Les connexions réelles restent à intégrer ; les exemples d’entraînement ne sont pas des prescriptions personnalisées.

La révision suivante explore un parcours de modification datée avec aperçu avant/après et acceptation ou refus, une association prévue/réalisée modifiable, l’activité libre et la séance manquée, les statuts de transfert simulés, l’édition illustrative des blocs et la saisie de contexte temporaire ou durable. Les associations, statuts et réponses sont des exemples locaux. L’éditeur emploie des champs textuels sans recalcul automatique : il ne remplace pas l’éditeur structuré nécessaire à la version connectée.

- Accueil : objectif, séance du jour, coach, rythme hebdomadaire et dernières activités.
- Semaine : séances consultables, exemple d’adaptation à accepter ou refuser, aperçu de la semaine suivante.
- Coach IA : conversation de démonstration, suggestions et lien vers une proposition.
- Activités : filtre par sport, fiche détaillée avec courbe illustrative, ressenti modifiable.
- Profil : préférences, objectif modifiable, connexions prévues et réglage des animations.
- Débrief : simulation du parcours vocal, transcription d’exemple corrigeable et note écrite associée à l’activité.
- Séance : aperçu des blocs et confirmation d’envoi simulée.

Les activités, métriques, courbes, séances et réponses du coach sont fictives et identifiées comme exemples. Le profil sportif et l’objectif reprennent les éléments communiqués par l’utilisateur ; son contexte médical reste privé et absent de la maquette. L’ajout d’une note, l’objectif, les animations et le choix d’adaptation sont conservés uniquement dans le navigateur pour essayer les parcours. Le calendrier suit la date locale, avec des séances de démonstration, pas un plan personnalisé.

Le parcours de démonstration n’appelle ni Garmin ni OpenAI et ne capture pas le microphone. La première conversation OpenAI réelle utilisait un contexte fictif, conservé dans `.local/coach.sqlite3`, avec 8 derniers échanges transmis au modèle, limite de 512 tokens par réponse, gestion d’erreur et compteurs de consommation. Cette étape a précédé le branchement aux données sportives décrit ci-dessous. Le modèle provisoire est `gpt-4.1-mini`, à réévaluer pour le coach final. Le serveur local se lance avec `.\run-app.cmd` sur le port 8766.

Cette première preuve sur profil fictif est maintenant conservée comme étape historique. La version actuelle sur le port 8766 relie le profil sportif, l’objectif, les informations confirmées et les résumés Garmin déjà importés. Les nouvelles discussions sont dans `.local/coach-personal.sqlite3`, avec une copie du contexte utilisé pour chaque réponse. Les champs sportifs sont initialisés depuis le profil local puis modifiables dans l’application ; les écritures vont dans `.local/athlete.sqlite3`. La base Garmin reste en lecture seule.

La mémoire commune est explicite et partagée entre discussions : un formulaire permet d’ajouter, corriger ou retirer une information durable ou temporaire. Les contraintes expirées sont exclues du prochain envoi. Les ressentis sont associés aux activités réelles et disponibles dans les nouvelles discussions. L’interface montre le contexte courant et celui de chaque réponse passée. Les contenus des échanges ne sont pas automatiquement promus en faits durables. La sélection actuelle contient au maximum 20 résumés d’activités et 30 informations confirmées ; les huit derniers échanges de la discussion complètent ce contexte.

Les coordonnées GPS, fichiers FIT, séries brutes et section santé du profil privé ne sont pas importés dans ce contexte. Les résumés et déclarations transmis conservent leur source, date et unités. L’analyse des séries détaillées, le rapprochement réel prévu/réalisé, la création de plans validables et les actions Garmin restent à intégrer. Les corrections du profil et de l’objectif ne régénèrent pas automatiquement le calendrier de démonstration.

Validation de la mémoire commune : 18 tests hors réseau passent. Deux appels réels ont retrouvé l’objectif, les trois résumés locaux et une information explicitement enregistrée dans deux discussions différentes (2 423 tokens cumulés). Cette information de test et le ressenti temporaire de vérification ont ensuite été retirés du contexte courant. L’enregistrement du profil, l’accès à l’analyse d’une activité, l’aperçu du contexte courant/historique et l’affichage mobile ont été vérifiés dans le navigateur.

Validation de cette étape : deux appels réels, 558 tokens cumulés ; une disponibilité fictive donnée au premier message a été retrouvée après rechargement au second message. Le changement de discussion et le retour à l’historique ont été vérifiés dans le navigateur, avec affichage mobile sans débordement horizontal. Treize tests hors réseau passent, dont six pour le coach et les limites HTTP. Les données privées Garmin n’ont pas été transmises pour ces essais.

Le serveur local expose uniquement `web/`, sans servir le `.env` ni `.local/`. Un manifeste et une icône préparent la suite ; l’installation PWA et le fonctionnement sur un véritable iPhone Safari restent à valider. Aucun mode hors ligne n’est ajouté.

Lancer `.\preview-ui.cmd` puis ouvrir `http://127.0.0.1:8765`. Les choix visuels restent réversibles avant le branchement aux données réelles.

# Choix techniques retenus

Le prototype de connexion utilise le connecteur non officiel [python-garminconnect](https://github.com/cyberjunky/python-garminconnect). L’utilisateur a choisi cette piste pour l’envoi de séances, sans attendre de demande Garmin Business. Son fonctionnement sur le compte et la montre doit être testé.

Le fichier local `.env` contient `GARMIN_API_KEY`, `GARMIN_USERNAME` et `GARMIN_PASSWORD`. Les deux dernières variables servent à la connexion non officielle. Les jetons sont stockés dans `.local/garmin-tokens`, hors Git. Un éventuel code MFA se saisit dans le terminal. Les secrets ne doivent pas apparaître dans les journaux, le navigateur ou la documentation.

La clé Garmin Personal est conservée pour une future lecture officielle des activités et données accessibles. Elle n’est pas utilisée pour authentifier le connecteur non officiel et ne donne pas accès à la Training API. [Offres Garmin](https://developer.garmin.com/gc-developer-program/overview/)

La Forerunner 955 accepte les entraînements personnalisés depuis Connect. [Manuel Garmin](https://www8.garmin.com/manuals/webhelp/GUID-9D99A9D4-467A-4F1A-A0EA-023184FEA3DD/EN-GB/GUID-6E339F62-28D2-4C2A-8534-F90D8C27D6E2.html)

L’API OpenAI alimente maintenant la première conversation de test sur contexte fictif. La clé personnelle a été configurée et un premier appel court réussi. Le serveur validera ensuite les paramètres de la séance et exécutera l’action Garmin après validation utilisateur. La mémoire applicative réunira profil, séances, résultats et notes ; elle ne sera pas automatiquement celle du présent chat. [Appels de fonctions OpenAI](https://developers.openai.com/api/docs/guides/function-calling)

# Replis et maintenance

Si l’envoi non officiel échoue, évaluer l’export FIT Workout avec transfert local testé sur la 955, ou la reproduction manuelle dans Connect. [Format Garmin FIT Workout](https://developer.garmin.com/fit/articles/file-types/workout.html)

Le connecteur doit rester isolé pour pouvoir être remplacé. Les changements d’authentification et d’interfaces Garmin peuvent imposer une maintenance. L’envoi d’une séance et sa réception effective sur la montre doivent avoir des statuts distincts.

# Vérifications avant réalisation complète

- Confirmer la connexion au compte avec les identifiants du `.env`, puis la reprise des jetons et l’éventuelle MFA.
- Lire les appareils et quelques activités récentes sans modifier le compte.
- Préparer une séance TEST, valider ses blocs, la publier puis vérifier la réception sur la Forerunner 955.
- Récupérer ensuite une activité enregistrée et synchronisée, sans doublon, avec son débrief.
- Tester les champs, métriques et profondeur d’historique réellement accessibles.
- Vérifier les conditions applicables au traitement des données Garmin par OpenAI.
- Choisir l’accès et le budget OpenAI, l’hébergement et la fréquence de synchronisation.
- Contrôler la confidentialité des secrets et des données, et prévoir une reprise après erreur.

La demande Garmin Business n’est pas un prérequis pour le prototype choisi.

# Option Garmin officielle ultérieure

Une demande Business pour la Training API pourra être réévaluée si nécessaire, mais elle n’est pas prévue dans le démarrage actuel. L’accès Personal reste la piste officielle de lecture personnelle.

# Preuve technique à réaliser en premier

Avant la réalisation complète de l’interface, tester une boucle courte : demande en français → séance structurée contrôlée → aperçu et validation → envoi avec la connexion retenue → présence sur la montre → activité enregistrée et synchronisée → import unique → débrief associé.

Critères de réussite : bons blocs et unités sur la montre ; aucun doublon après relance ; distinction entre envoi à Connect et réception confirmée sur la montre ; conservation du ressenti ; reprise après erreur ; secrets absents du navigateur et des journaux. Une confirmation de publication dans Connect ne suffit pas à affirmer que la montre a reçu la séance.

# Ordre de réalisation

1. Connexion locale et reprise des jetons validées ; saisie MFA disponible, non sollicitée pendant les essais.
2. Création et transfert de la séance TEST validés par l’utilisateur.
3. Import détaillé, stockage et exports locaux validés. Ajouter le profil sportif, les objectifs de course, les contraintes datées et le journal de ressenti, puis relier le résultat à la séance prévue.
4. Première maquette interactive réalisée : recueillir le retour sur le visuel et les parcours, puis affiner l’interface mobile.
5. Relier l’interface au stockage et à Garmin, puis connecter OpenAI : coach IA utilisant ces données pour générer un plan vers l’objectif et proposer ses adaptations, avec aperçu et validation des séances avant envoi. Implémenter le vrai débrief vocal et valider la PWA sur iPhone Safari.
6. Analyses de progression, planning adaptable et extension multisport.

Le prototype `garmin_probe.py` reste en lecture seule. Le script distinct `garmin_test_workout.py` a permis le test d’écriture et de demande de transfert. Les coûts et l’hébergement restent à choisir.
