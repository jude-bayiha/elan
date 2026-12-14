# Feuille de route

L’objectif d’Élan est de rendre la partie visible d’une page utilisable le plus tôt possible sur une connexion lente. Une page peut encore télécharger des photos hors écran alors que l’article se lit déjà. C’est cette avance qui nous intéresse.

## 1. Savoir où le temps est passé

- [ ] Séparer les mesures du document, des feuilles CSS, des scripts, des polices, des images et des requêtes de données. Pour chaque famille, compter les ressources découvertes avant le premier affichage, les durées observables et les tailles indisponibles. Préserver les chargements parallèles dans l’analyse pour éviter d’additionner des temps qui se chevauchent.
- [ ] Distinguer sur une page de test le temps de transfert d’un script et le temps consacré à son exécution. Vérifier les effets sur le premier affichage en faisant varier un seul délai à la fois.
- [ ] Mesurer le moment où le contenu principal devient visible à l’aide de Largest Contentful Paint lorsque le navigateur le permet. Conserver une mesure distincte du premier affichage et compter les observations manquantes.
- [ ] Distinguer les premières visites, les visites suivantes et les revalidations dans le banc d’essai, sans stocker les adresses dans le journal.
- [ ] Construire trois pages locales reproductibles avec un article illustré, une galerie et une interface dont les ressources arrivent tard. Simuler des débits partagés et plusieurs latences.

**Pour valider cette étape**, reproduire les temps de référence avec le mode témoin, préciser le nombre de mesures et publier des résultats agrégés sur données synthétiques.

## 2. Réduire l’attente avant le contenu visible

- [ ] Tester la préparation d’une connexion sur les origines publiques utiles lorsque le coût de connexion est élevé.
- [ ] Déterminer quand il vaut mieux laisser la priorité aux styles, aux polices et à l’image principale.
- [ ] Comparer le budget de préchargement fixe à un budget adapté au débit et au taux de réutilisation. Commencer par simuler la décision sans télécharger de contenu supplémentaire.

**Pour conserver une optimisation**, vérifier que le délai médian diminue sur les scénarios ciblés. Examiner également les visites lentes au 90e centile, le chargement complet et les octets envoyés par le serveur. Documenter toute régression.

## 3. Éviter le travail inutile

- [ ] Détecter plus tôt une liaison déjà saturée et réduire les requêtes parallèles.
- [ ] Vérifier le comportement avec plusieurs onglets, une connexion instable et un cache chaud.
- [ ] Automatiser les essais de repli lors d’un changement de contenu, d’autorisation ou de politique de cache.

Chaque expérimentation doit pouvoir être suspendue. Les contenus privés restent exclus du découpage et les résultats publics doivent être reproductibles sans historique de navigation personnel.
