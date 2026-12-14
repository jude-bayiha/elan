# Élan

**Afficher plus tôt ce qui compte sur une page, même sur une connexion lente.**

Élan est un prototype pour Firefox sous Linux. Imagine une galerie de vingt photos dont deux seulement sont à l’écran. Élan repère les images visibles et leur donne la priorité quand une requête supplémentaire peut aider. Lors d’une visite suivante, il peut aussi anticiper une ressource publique que le navigateur avait découverte tardivement.

[Guide Firefox](docs/firefox.md) · [Essais et résultats](docs/essais.md) · [Téléchargeur](docs/telechargements.md) · [Feuille de route](ROADMAP.md)

## Essayer Élan

Il faut Linux, Python 3.10 ou ultérieur et Requests pour le moteur. L’intégration Firefox utilise une installation native de Firefox 128 ou ultérieur et le Python système dans `/usr/bin/python3`. La fenêtre du téléchargeur ajoute PyGObject, GTK 4.10 et libadwaita 1.4 ou ultérieurs.

```bash
git clone https://github.com/jude-bayiha/elan.git
cd elan
./elan --help
```

**Pour une démonstration sans installation**, lance `python3 -m tests.demo`. Elle télécharge un fichier de test depuis un serveur temporaire sur la machine.

**Pour essayer l’extension dans un profil dédié**, exécute ces commandes depuis le dossier du projet, sans droits administrateur.

```bash
./installer.py
./elan --firefox
```

L’installation ajoute les lanceurs et le moteur de messagerie native dans ton compte Linux. Le module expérimental est chargé temporairement. Pour préparer ton navigateur habituel, consulte d’abord le [guide des profils et du retrait](docs/firefox.md). La commande `./installer.py --retirer` désinstalle les composants d’Élan et conserve le profil dédié et les téléchargements.

## Observer l’effet sur une page

1. Ouvre une page dans le profil de test et consulte le panneau **Élan**. Repère le premier affichage et le délai de chargement des images visibles.
2. Ouvre **Rendu** pour voir le transfert HTML et les requêtes en cours avant le premier affichage. Le tableau distingue les styles, les scripts, les polices, les images, les appels de données et les autres ressources.
3. Dans **Décisions**, sélectionne JavaScript, les styles CSS ou les polices. Tu peux voir pourquoi Élan a retenu ou écarté les requêtes de la page et consulter les totaux du journal local.
4. Recharge la même page dans le même onglet. Compare les fichiers retenus à la première visite aux préchargements lancés à la deuxième. Recommence en **mode témoin**, puis alterne les deux modes sur plusieurs séries.
5. Si l’application change d’adresse sans recharger la page, ouvre une autre vue et consulte **Vues**. Repère le premier changement visible, le moment où la vue semble stable et les requêtes lancées entre les deux.
6. Consulte **Bilan** ou exécute `./elan --stats`. Vérifie les délais, les requêtes admissibles et les octets supplémentaires inutilisés.

Un assemblage réussi indique que des octets reçus en parallèle ont servi. Le gain se mesure sur le délai d’affichage. Quand la connexion est saturée, chaque requête supplémentaire peut retarder le reste de la page. Les [essais sur serveur local](docs/essais.md) décrivent des cas favorables et défavorables.

## Comment ça fonctionne

- [L’extension](firefox/) peut anticiper les styles, les polices, les scripts classiques et les images admissibles. Les [règles de sélection](docs/firefox.md#ce-qui-change-pendant-la-navigation) limitent les préchargements à trois fichiers publics et 384 Kio par page.
- [L’ordonnanceur](firefox/scheduler.js) partage au plus deux requêtes de plage supplémentaires entre les onglets. Il peut les différer brièvement pour laisser avancer le document et ses dépendances. Firefox garde la main sur l’analyse du HTML et l’exécution du JavaScript.
- [Le moteur local](elan_dl/browser_host.py) calcule les bornes et vérifie les résultats. Firefox reste responsable du trafic de la page et peut poursuivre le transfert initial en cas d’erreur.
- [Le téléchargeur autonome](docs/telechargements.md) traite les liens directs depuis GTK ou le terminal. Il sait vérifier une empreinte SHA-256.

Depuis la 0.9, Élan peut anticiper un module JavaScript public et versionné lors d’une nouvelle visite. Quand tu changes de vue dans une application, il peut différer les requêtes supplémentaires d’images pendant un import ou un appel de données. Il ne déclenche aucun appel d’API à ta place. Le journal sépare chaque transition observée du chargement du document.

Un bouton peut apparaître avant que son gestionnaire de clic soit prêt. Dans les [essais React et Svelte](docs/essais.md#démarrage-et-changement-de-vue-avec-react-et-svelte), un clic de test permet de vérifier qu’il répond. En navigation ordinaire, Élan se limite aux indices visuels et réseau.

Élan agit dans le profil où le module est actif et sur les fichiers confiés au téléchargeur. La capacité physique de l’accès Internet reste la même.

## Confidentialité

Le module peut observer les requêtes HTTP et HTTPS et modifier certaines réponses. Il est désactivé en navigation privée. Les requêtes avec cookie ou en-tête d’autorisation sont exclues du découpage. Pour tes premiers essais, utilise des pages publiques sans données sensibles.

Le journal local est activé par défaut. Il contient des horaires, des volumes et des codes de décision, sans URL, domaine ni cookie. Désactive **Journal local** pour suspendre son écriture. Les [détails de conservation et d’effacement](docs/firefox.md#journal-local-de-firefox) décrivent les deux fichiers locaux. Garde les journaux bruts hors des tickets et des contributions.

## Développer

Lance `python3 -m unittest discover -v` depuis la racine. GJS permet d’exécuter les tests JavaScript. Le test graphique nécessite une session d’affichage et les dépendances GTK. Le [guide de contribution](CONTRIBUTING.md) explique comment découper une évolution en micro-commits et vérifier ses performances.
