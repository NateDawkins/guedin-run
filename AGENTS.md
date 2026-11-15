# Consignes de développement — Guedin Run

Ces consignes s'appliquent à tout le dépôt et aux prochaines demandes de développement.

## Suivi sur GitHub

- Garder `main` stable. Après l'import initial, ne pas développer ni pousser directement sur `main`.
- Avant de travailler, vérifier l'état Git, les changements locaux et la branche de départ. Ne jamais écraser le travail existant ni réécrire un historique partagé.
- Créer une branche dédiée par demande, depuis la dernière version de `main` : `feat/<sujet>`, `fix/<sujet>`, `docs/<sujet>` ou `chore/<sujet>`. Utiliser un worktree si des travaux en cours doivent être isolés.
- Réaliser des changements cohérents et limités au sujet, avec des commits lisibles qui expliquent leur intention. Référencer l'issue GitHub lorsqu'elle existe.
- Exécuter les vérifications adaptées aux fichiers modifiés avant de publier. Pour Python : `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. Pour JavaScript : `node --test tests/*.test.cjs`. Ne pas déclencher d'appels payants, de modifications Garmin ou de transferts vers la montre pour de simples validations.
- Pousser la branche sur GitHub et ouvrir une Pull Request (PR, équivalent d'une Merge Request/MR) vers `main`. Une demande encore incomplète doit rester en brouillon.
- Décrire dans la PR le problème, les changements, les validations effectuées et les limites connues ; joindre un aperçu utile pour les changements visuels. Signaler clairement tout contrôle impossible ou en échec.
- Pour chaque demande terminée, créer la PR puis la fusionner sans redemander confirmation lorsque tous les tests applicables et les contrôles requis passent, que les conflits sont résolus et qu'aucun blocage de revue ou de protection de branche ne subsiste. Cette autorisation permanente vient de l'utilisateur ; respecter toute demande ultérieure de laisser une PR ouverte ou en brouillon. Ne pas forcer un push ni contourner une protection de branche. Si un contrôle nécessaire échoue ou reste impossible, signaler le blocage au lieu de fusionner.
- Après la fusion, synchroniser le dépôt local sur `main` sans écraser de changements locaux et vérifier que le code fusionné correspond à la version validée. Fermer les anciennes PR devenues obsolètes ou remplacées, après avoir vérifié que leur travail utile est intégré ou explicitement abandonné. Conserver leur historique ; ne pas fermer une PR indépendante encore utile. Supprimer les branches de travail entièrement intégrées lorsqu'elles ne portent aucun travail local ou distant à conserver.

## Confidentialité et qualité

- Ne jamais versionner de secrets, jetons, identifiants Garmin/OpenAI, fichiers `.env` réels, bases personnelles, exports ou données de session. Conserver les données privées dans `.local/` et maintenir `.gitignore` ; seul `.env.example` avec valeurs fictives ou vides peut être suivi.
- Examiner les fichiers ajoutés avant chaque commit, y compris les captures d'écran et les fixtures, pour éviter de publier des données personnelles.
- Mettre à jour la documentation lorsque le comportement, la configuration ou les commandes changent.
- À la livraison, préciser la branche, les validations, le commit publié, le lien et l'état de la PR (fusionnée ou bloquée), ainsi que le nettoyage réalisé.

L'import initial du projet sur GitHub peut créer et publier directement le premier commit sur `main`. Les développements suivants suivent le circuit branche → commits → PR → revue → fusion.
