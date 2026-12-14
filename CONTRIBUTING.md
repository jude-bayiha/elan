# Contribuer à Élan

## Un changement vérifiable par commit

Prépare une branche courte depuis `main`. Choisis un message en français qui nomme la partie du projet et l’effet du changement. Par exemple, `fix(firefox): éviter une plage sur une image revalidée`.

Un micro-commit doit être compréhensible, testable et réversible seul. Garde un correctif et son test de régression ensemble. Isole les renommages, les changements de comportement et les essais indépendants. Une seule ligne suffit si elle règle un problème complet. Si un commit casse le projet jusqu’au suivant, regroupe-les.

## Vérifier le changement

À la racine, avec Python 3.10 ou ultérieur et Requests, lance les tests locaux.

```bash
python3 -m unittest discover -v
git diff --check
git diff --cached --check
```

Installe GJS pour les tests des règles et de l’ordonnanceur. Le test de la fenêtre s’exécute avec GTK, libadwaita, PyGObject et une session graphique. Vérifie les motifs des tests ignorés.

Pour un changement dans Firefox, reproduis au moins le cas concerné ainsi qu’un cas de repli. Le [guide des essais](docs/essais.md) décrit les prérequis et les profils jetables. Pour le moteur HTTP, utilise `python3 -m tests.demo` et `python3 -m tests.debit`. Les deux démonstrations restent en local. L’option `--internet` et le script autonome `test_segments.py` consomment des données Internet.

## Proposer une optimisation

Précise l’hypothèse, le scénario, les versions et les conditions réseau. Alterne les essais avec et sans intervention. Distingue les visites à cache froid et à cache chaud. Indique les délais, le nombre d’essais, les octets inutiles, les replis et les éventuels échecs de décodage. Un cas défavorable est aussi utile qu’un cas favorable.

## Protéger les données

Utilise des pages de test et des chiffres agrégés dans les contributions. Ne joins ni profil Firefox, ni historique, ni journaux bruts, ni cookies, ni lien privé. Si un problème touche à des données de session, évite les détails sensibles dans les tickets publics.
