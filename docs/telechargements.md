# Téléchargeur de fichiers

Dans le menu des applications, ouvrir **Élan**, coller un lien direct et cliquer sur **Télécharger**. Le dossier de destination et le nombre maximal de connexions sont modifiables. Un fichier de même nom est conservé et la fenêtre propose automatiquement un nouveau nom numéroté.

Depuis le répertoire du projet, lancer la fenêtre avec `./elan`. Dans un terminal, cette commande télécharge une archive avec quatre connexions au maximum.

```bash
./elan -j 4 -o git.tar.xz https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

- Utiliser `-j 1` pour télécharger sans segmentation. Élan garde un plafond par défaut de 4 connexions. Les valeurs de 9 à 16 activent le mode expérimental du téléchargeur. Elles ne modifient aucun réglage de Firefox.
- Utiliser `--sha256 EMPREINTE` pour vérifier la somme publiée par une source de confiance avant de conserver le fichier. Sans empreinte fournie, Élan calcule la somme et l’affiche. Ce calcul seul ne certifie pas l’origine du fichier.
- Utiliser `-o CHEMIN` pour changer le nom ou le dossier. Dans le terminal, si la cible existe, le transfert est refusé.
- Pour annuler, cliquer sur **Annuler** ou utiliser Ctrl+C. Lors d’une attente réseau, l’arrêt peut prendre quelques secondes. Les transferts interrompus ne sont pas repris après fermeture.
- Pour un lien signé ou privé, privilégier la fenêtre. Dans un terminal, une URL peut rester dans l’historique.

## Comparer les débits

La commande suivante télécharge le fichier **deux fois**, sans conserver de copie. Elle consomme environ 15 Mio pour cet exemple, hors éventuelles nouvelles tentatives.

```bash
./elan --comparer https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

La mesure inclut l’établissement des connexions et le transfert, jusqu’à la dernière écriture. Le calcul final de l’empreinte et la synchronisation du disque sont exclus. Élan commence par le flux unique et ne compare les débits que si les deux sommes SHA-256 sont identiques. Un seul passage peut être influencé par les fluctuations du Wi-Fi, le serveur et les caches.

La démonstration locale utilise temporairement un serveur sur 127.0.0.1 qui limite chaque connexion à 1 Mio/s. Aucun accès Internet n’est nécessaire.

```bash
python3 -m tests.demo
python3 -m unittest discover
```

### Quand peut-on gagner un facteur 10 ?

Pour télécharger les mêmes octets dix fois plus vite, il faut que le serveur et tout le trajet jusqu’au PC puissent fournir au total au moins dix fois le débit obtenu avec une seule connexion. Élan demande [des parties distinctes du fichier](https://developer.mozilla.org/fr/docs/Web/HTTP/Guides/Range_requests) en parallèle. Cela peut aider quand chaque flux laisse beaucoup de capacité inutilisée. Si le débit total disponible est déjà atteint, les requêtes supplémentaires prennent du temps.

Le mode expérimental monte par paliers de 2, 4, 8 puis 16 connexions, dans la limite choisie. Chaque palier utilise une courte série de plages. Le débit doit progresser d’au moins 10 % pour poursuivre la montée. Au premier échec, le meilleur nombre de connexions déjà essayé devient le plafond du transfert. Si deux connexions suffisent à constater cette absence de gain, Élan finit avec un seul flux par blocs de 8 Mio au maximum. Un fichier court peut finir avant que le plafond soit atteint.

Dans la fenêtre **Élan**, modifier **Connexions simultanées** pour un lien direct dont le serveur accepte plusieurs connexions. Pour mesurer le gain avant de choisir, la commande `./elan --comparer -j 16 URL` télécharge deux fois le fichier et ne garde aucune copie. Un facteur inférieur à 1 indique que le flux unique a été plus rapide. Revenir à 4 pour conserver le réglage habituel.

Le [banc d’essai](../tests/debit.py) vérifie les empreintes SHA-256 et produit un relevé JSON. La première commande reste sur la machine. La deuxième télécharge quatre fois la même archive SQLite, pour environ 11 Mio au total. La dernière compare deux transferts de l’archive Git, pour environ 15 Mio.

```bash
python3 -m tests.debit
python3 -m tests.debit --internet
./elan --comparer -j 16 https://cdn.kernel.org/pub/software/scm/git/git-2.47.0.tar.xz
```

### Essai sur serveur local

- [Serveur local, 48 Mio](../mesures/debit-local.json). Avec 3 Mio/s disponibles **par connexion**, le débit a été multiplié par 12,48 par rapport au flux unique et par 4,10 par rapport au plafond habituel de 4. Avec les mêmes 3 Mio/s **partagés**, les trois réglages ont pris environ 16 secondes. Un passage par réglage et par scénario, sans utiliser le Wi-Fi.

## Fonctionnement

Le premier bloc de 128 Kio sert à mesurer le débit et à vérifier les requêtes HTTP Range. Si le serveur répond avec tout le fichier, Élan conserve ce transfert. Si les plages sont utilisables, il essaye deux connexions puis ajuste leur nombre et la taille des blocs. Les flux qui terminent rapidement prennent les plages suivantes. Les connexions sont réutilisées lorsque le serveur le permet.

Élan vérifie les bornes de chaque réponse et utilise un identifiant de version fort ou une date suffisamment ancienne avec If-Range. Si aucun de ces indicateurs n’est disponible, la segmentation exige une empreinte attendue explicite. Un changement de version ou une plage incohérente déclenche un nouveau téléchargement complet sur une connexion. Une interruption temporaire sur une plage ultérieure peut déclencher deux nouvelles tentatives. Un refus HTTP 429 met fin au transfert.

Les segments sont écrits à leur position dans un fichier temporaire privé du dossier choisi. Après validation, Élan publie le fichier sans écraser une cible existante. Le dossier doit accepter les liens physiques, comme sur ext4 ou Btrfs.

## Portée du téléchargeur autonome

Dans Firefox, seul un profil où le module est chargé bénéficie de l’optimisation. Le téléchargeur séparé traite les liens directs transmis à Élan. Les flux vidéo en direct, les jeux et le trafic général des autres applications restent en dehors de ce prototype. Il ne modifie ni le Wi-Fi, ni le DNS, ni le proxy, ni le noyau. Aucun service ne tourne au démarrage.

Un gain est possible lorsqu’un seul flux utilise mal la liaison. Si une connexion remplit déjà la capacité disponible, les demandes supplémentaires peuvent ralentir le transfert.
