# Feuille de route

L’objectif d’Élan est de rendre la partie visible d’une page utilisable le plus tôt possible sur une connexion lente. Une page peut encore télécharger des photos hors écran alors que l’article se lit déjà. C’est cette avance qui nous intéresse.

## 1. Savoir où le temps est passé

- [x] Séparer les mesures du document, des feuilles CSS, des scripts, des polices, des images et des requêtes de données. Le [panneau Rendu et le journal](docs/firefox.md#journal-local-de-firefox) distinguent les durées qui se chevauchent au sein de chaque famille.
- [x] Expliquer les choix de préchargement du JavaScript, des styles et des polices par famille, sur une page et dans le bilan local.
- [x] Vérifier le démarrage de deux applications de test, l’une avec React sur du HTML livré par le serveur et l’autre avec Svelte côté navigateur.
- [x] Distinguer les changements de vue du chargement initial et relever les modules, les appels de données et l’apparition d’un contrôle visible sans journaliser les chemins ni les interactions.
- [x] Vérifier par un clic dans les [applications de test](docs/essais.md#démarrage-et-changement-de-vue-avec-react-et-svelte) que le bouton répond après l’hydratation ou le montage.
- [ ] Tester les transitions qui lancent les données avant de changer l’adresse et celles qui gardent la même adresse. Mesurer les faux positifs sur une page dont le contenu se met à jour en continu.
- [ ] Distinguer sur une page de test le temps de transfert d’un script et le temps consacré à son exécution. Vérifier les effets sur le premier affichage en faisant varier un seul délai à la fois.
- [x] Relever le plus grand élément affiché (LCP) au moment du bilan initial lorsque Firefox le permet. Garder cette durée et son nombre d’observations séparés du premier affichage.
- [ ] Compléter le LCP provisoire au premier geste ou au masquage de la page. Compter séparément les observations manquantes.
- [x] Distinguer les premières visites, les visites suivantes et les revalidations dans le banc d’essai, sans stocker les adresses dans le journal.
- [ ] Construire trois pages locales reproductibles avec un article illustré, une galerie et une interface dont les ressources arrivent tard. Simuler des débits partagés et plusieurs latences.

**Pour valider cette étape**, reproduire les temps de référence avec le mode témoin, préciser le nombre de mesures et publier des résultats agrégés sur données synthétiques.

## 2. Réduire l’attente avant le contenu visible

- [ ] Tester la préparation d’une connexion sur les origines publiques utiles lorsque le coût de connexion est élevé.
- [x] Donner une priorité bornée au document, aux styles, aux polices et aux scripts. Vérifier le coût des préchargements sur une page à découverte tardive.
- [x] Anticiper un module public versionné dans les cas simples et différer les plages d’images pendant une navigation interne.
- [ ] Mesurer le compromis entre l’attente des dépendances et le chargement de l’image principale sur des pages représentatives.
- [ ] Comparer le budget de préchargement fixe à un budget adapté au débit et au taux de réutilisation. Commencer par simuler la décision sans télécharger de contenu supplémentaire.

**Pour conserver une optimisation**, vérifier que le délai médian diminue sur les scénarios ciblés. Examiner également les visites lentes au 90e centile, le chargement complet et les octets envoyés par le serveur. Documenter toute régression.

## 3. Éviter le travail inutile

- [ ] Détecter plus tôt une liaison déjà saturée et réduire les requêtes parallèles.
- [ ] Vérifier le comportement avec plusieurs onglets, une connexion instable et un cache chaud.
- [ ] Automatiser les essais de repli lors d’un changement de contenu, d’autorisation ou de politique de cache.

Chaque expérimentation doit pouvoir être suspendue. Les contenus privés restent exclus du découpage et les résultats publics doivent être reproductibles sans historique de navigation personnel.
