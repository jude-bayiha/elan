# Reproduire les essais de navigation

Les tests utilisent un serveur local, des profils Firefox jetables et une image PNG générée pour le test. Le test HTTPS utilise OpenSSL et certutil pour créer un certificat local et une autorité temporaire dans chaque profil de test. Ces fichiers sont détruits à la fin. La page charge douze feuilles de style avec 100 ms de délai et une image de 1,32 Mio. La première série limite le transfert de l’image à 768 Kio/s par requête. Les modes avec le suffixe fast enlèvent cette limite. Chaque essai vérifie que Firefox a bien décodé l’image jusqu’à sa dernière ligne.

```bash
python3 -m tests.firefox_demo --https direct parallel parallel direct direct parallel
python3 -m tests.firefox_demo --https direct-fast fast fast direct-fast direct-fast fast
python3 -m tests.firefox_demo --https changed wrong cookies private ignore no-host repeat paused archive large
python3 -m tests.firefox_demo --https --zip parallel paused cookies no-host repeat wrong
python3 -m unittest tests.test_policy tests.test_journal tests.test_browser_host
python3 -m tests.firefox_demo --https --zip medium medium-fast versioned cdn-transform cdn-vary cdn-late-query
python3 -m tests.firefox_demo --https --zip cookies-signed cdn-unknown cdn-implicit cdn-change-policy cdn-multiple
python3 -m tests.firefox_demo --https --zip cdn-refresh cdn-unchanged
python3 -m tests.firefox_demo --https --zip report control nolog blocked startup early-pause mid-pause
python3 -m tests.firefox_demo --https --zip cdn-parallel cdn-size cdn-signed cdn-private cdn-denied cdn-veto
python3 -m tests.firefox_demo --https --zip cdn-connect cdn-shared cdn-control cdn-late cdn-budget
python3 -m tests.firefox_demo --https --zip gallery-tabs gallery-small gallery-queue
python3 -m tests.firefox_demo --https --zip gallery-control gallery
python3 -m tests.latence
python3 -m tests.firefox_demo --https --zip shared-control shared shared shared-control shared shared-control
```

Le mode `--zip` charge une copie du module instrumentée pour les tests, via Marionette sur une adresse locale temporaire du profil jetable. Il teste le fonctionnement sans les préférences de débogage du lanceur dédié et sans augmenter le plafond HTTP/1.1. Le ZIP à installer dans le profil habituel ne contient aucun code de test.

## Démarrage et changement de vue avec React et Svelte

Ces deux essais facultatifs utilisent les [applications de test](../tests/frameworks/). Ils nécessitent les mêmes outils HTTPS et la même police que les essais de rendu ci-dessous. La préparation initiale nécessite Node.js, npm et une connexion au registre de paquets. Les dépendances et les fichiers produits restent dans un dossier temporaire, hors de l’extension.

```bash
atelier=$(mktemp -d)
cp tests/frameworks/* "$atelier/"
(
  set -e
  cd "$atelier"
  npm install --ignore-scripts --no-audit --no-fund react@19.1.1 react-dom@19.1.1 svelte@5.38.10 esbuild@0.25.10
  node compile.mjs
  ./node_modules/.bin/esbuild react.jsx svelte.js --bundle --minify --format=esm --jsx=automatic --outdir=dist
)
ELAN_FRAMEWORKS="$atelier/dist" python3 -m tests.firefox_demo --https --zip cdn-render-react cdn-render-svelte
```

Le profil Firefox jetable ne contacte que les serveurs locaux. React doit rendre interactif le bouton livré dans le HTML sans le remplacer. Svelte doit le créer dans un conteneur vide. L’application de test déclenche un premier clic à la fin de l’hydratation ou du montage. Son gestionnaire relève le temps depuis le début de la navigation. Il mesure une réponse effective à cet instant. Il ne recherche pas la toute première milliseconde où l’application aurait pu répondre. Cette sonde est absente de l’extension.

Après le relevé initial, un deuxième clic change le chemin, importe un module et demande des données. Le serveur attend respectivement 80 et 340 ms avant de répondre. Le test vérifie toutes les 20 ms que le bouton affiche « Vue 2 ». Élan doit produire une ligne `vue` rattachée à chaque document, identifier l’import et l’appel de données, et éviter de confondre « Chargement » avec l’interface stabilisée. Chaque fichier n’est demandé qu’une fois par visite.

### Mesures de la 0.9

Chaque commande alterne l’ordre des modes sur trois paires de profils neufs. Chacun effectue deux visites du même chemin. Exécuter les commandes successivement sur une machine au repos.

```bash
ELAN_FRAMEWORKS="$atelier/dist" python3 -m tests.mesure_rendu --application react
ELAN_FRAMEWORKS="$atelier/dist" python3 -m tests.mesure_rendu --application svelte
```

Le serveur local retarde volontairement de 550 ms la découverte de la feuille CSS et du module public versionné. L’origine externe partage 500 000 octets/s entre les réponses. Les chiffres ci-dessous sont les médianes en millisecondes avec Firefox 162.0. Les colonnes de la deuxième visite regroupent trois observations par mode.

| Application | Mode | Bouton, visite 1 | Affichage, visite 2 | Bouton, visite 2 | Clic vers « Vue 2 », visite 2 |
| --- | --- | ---: | ---: | ---: | ---: |
| [React 19](../mesures/react-09.json) | Témoin | 1 342 | 87 | 1 210 | 577 |
| React 19 | Actif | 1 326 | 63 | 656 | 532 |
| [Svelte 5](../mesures/svelte-09.json) | Témoin | 869 | 696 | 864 | 574 |
| Svelte 5 | Actif | 903 | 699 | 686 | 514 |

Sur la deuxième visite, les deux modes transfèrent le même volume de corps de réponses externes, soit 203 419 octets pour React et 48 765 pour Svelte. Élan a pu demander le module et le CSS plus tôt. Sur Svelte le premier affichage varie de 3 ms et la première visite prend 34 ms de plus en mode actif. Les trois paires ne suffisent pas pour conclure sur ces écarts ni sur les petites différences de durée de transition. Le scénario ne simule ni les pertes Wi-Fi ni le débit des sites réels.

Les scénarios suivants fonctionnent sans Node.js. Ils contrôlent aussi le panneau **Vues**, le mode témoin, le refus d’anticiper un module accompagné d’autres imports, le remplacement rapide d’une vue et l’attente d’une plage d’image pendant un appel de données.

```bash
python3 -m tests.firefox_demo --https --zip cdn-render-app cdn-render-app-control cdn-render-graph cdn-render-rapid priority-view
```

## Rendu du document et des dépendances

Ces scénarios nécessitent aussi `fc-list` et une police TrueType système de moins de 260 ko couvrant la lettre A, par exemple Caladea. Le serveur local lit la police depuis `/usr/share/fonts`. Le dépôt ne contient aucun fichier de police.

```bash
python3 -m tests.firefox_demo --https --zip priority-html priority-script
python3 -m tests.firefox_demo --https --zip cdn-render cdn-render-control cdn-render-private cdn-render-guard
python3 -m tests.mesure_rendu
```

Dans les deux premiers cas, le serveur attend le début de la requête d’image puis retient la fin du HTML ou le corps du script pendant 320 ms. Le test vérifie que l’image arrive correctement et qu’aucune plage supplémentaire ne part avant la libération du document ou du script.

Le [scénario de rendu](../tests/rendu.py) utilise deux origines HTTPS locales. Le serveur partage 500 000 octets/s entre les corps de réponse. Un script retarde de 550 ms la découverte d’une feuille de style et d’un script public. Chaque requête de la seconde origine attend aussi 65 ms. La page vérifie la couleur appliquée, le chargement de la police, la réponse d’un appel Fetch et l’ordre exact d’exécution des scripts. Le serveur compte les demandes de chaque fichier. Les variantes `private` et `guard` vérifient respectivement les réponses privées et le couple formé par un script avec empreinte d’intégrité et une URL de police contenant un paramètre sensible.

### Fichiers versionnés avec Élan 0.8

```bash
python3 -m tests.firefox_demo --https --zip cdn-render-build cdn-render-build-control cdn-render-query
python3 -m tests.firefox_demo --https --zip cdn-render-connect cdn-render-referrer
python3 -m tests.firefox_demo --https --zip cdn-render-chunked cdn-render-cors cdn-render-blind
python3 -m tests.mesure_rendu --versions
```

Le scénario `build` utilise une feuille CSS avec `?version=3.8.1`, un script classique avec `?v=0a4c17bf` et une police TrueType servie sous un ancien type MIME. Les [mesures finales de la 0.8 sur Firefox 162](../mesures/rendu-08.json) portent sur trois paires d’essais. Chaque essai ouvre un profil neuf puis charge deux fois la même page. L’ordre des modes alterne entre les paires. Le mode témoin est celui de la même extension, avec l’accélération désactivée. Les valeurs sont des médianes en millisecondes.

| Mesure | Témoin | Élan actif |
| --- | ---: | ---: |
| Première visite, fin du chargement initial | 1 203 | 1 188 |
| Deuxième visite, premier affichage (FCP) | 941 | 696 |
| Deuxième visite, fin de DOMContentLoaded | 935 | 689 |
| Deuxième visite, fin du chargement initial | 939 | 692 |

Au deuxième passage, le premier contenu apparaît 245 ms plus tôt en médiane, soit 26 % de délai en moins. Le serveur a livré un seul exemplaire du CSS et du script par visite. Les six revisites ont transféré chacune 112 108 octets sur la seconde origine, hors en-têtes et TLS. La police était déjà disponible. Le faible écart au premier passage ne suffit pas à conclure à un gain. Le délai artificiel de 550 ms favorise l’anticipation. Ces mesures ne prédisent pas l’effet sur une application React ou Svelte, ni sur les sites d’un profil habituel.

Les autres variantes vérifient les motifs d’exclusion. Dans `query`, le chemin reçoit un paramètre à la deuxième visite. Dans `connect`, le partage externe manque pour le script et la feuille. Dans `referrer`, le serveur vérifie l’absence d’en-tête `Referer` pour la feuille. Les variantes `chunked` et `cors` omettent `Content-Length`, avec et sans `Timing-Allow-Origin`. La taille peut rester accessible au module même si le site ne la voit pas. La variante `blind` masque explicitement cette mesure dans la copie de test pour vérifier qu’Élan renonce au préchargement.

### Résultats avec Élan 0.7

Les [six doubles visites sur Firefox 162](../mesures/rendu-07.json) alternent l’ordre des modes sur trois séries. Chaque double visite commence dans un profil neuf. Les temps sont des médianes en millisecondes.

| Mesure | Témoin | Élan actif |
| --- | ---: | ---: |
| Première visite, chargement initial | 1 228 | 1 253 |
| Deuxième visite, premier affichage (FCP) | 959 | 681 |
| Deuxième visite, fin de DOMContentLoaded | 956 | 675 |
| Deuxième visite, fin du chargement initial | 958 | 679 |

Au deuxième passage, le premier contenu apparaît 278 ms plus tôt en médiane, soit 29 % de délai en moins. Élan a anticipé le CSS et le script. Firefox a réutilisé la police en mémoire. Dans chacun des six cas, le serveur de dépendances a reçu deux demandes et servi 112 108 octets de corps de réponse, hors en-têtes et TLS. L’événement `load` peut précéder la première peinture à l’écran.

La première visite ne montre aucun gain. Le faible nombre de séries et la découverte volontairement tardive des fichiers limitent la portée du résultat. Le test mesure une réduction d’attente sur cette page, sans établir d’amélioration du débit Internet ni du temps d’exécution du JavaScript. Une ressource déjà découverte tôt, en cache ou différente à la visite suivante peut rendre une anticipation inutile.

## Résultats historiques sur serveur local

Ces mesures illustrent les compromis observés lors du développement. Elles ne caractérisent pas les performances de la version courante sur le Web.

Les [six essais de la version 0.5](../mesures/firefox-05.json) chargent 20 images de 1,32 Mio sur un même serveur local, toutes demandées immédiatement. Seules les images 5 et 6 se trouvent à l’écran. Le serveur partage 500 000 octets/s entre tous les transferts d’un même essai. Les deux images ont été ciblées lors des trois passages actifs. Le délai médian des images visibles descend de 17,185 à 12,039 secondes. Le chargement complet passe de 55,642 à 56,000 secondes, avec 107 732 octets supplémentaires en médiane côté serveur. Ce scénario volontairement favorable à la priorisation ne permet pas de prévoir le gain sur un site particulier.

`gallery-small` vérifie que vingt petites images restent en chargement normal. `gallery-queue` vérifie que deux images plus lentes peuvent obtenir une plage après libération des créneaux. `gallery-tabs` teste le choix entre un onglet visible et un onglet masqué. Les essais `early-pause` et `mid-pause` vérifient le décodage après suspension avant les premiers octets et pendant une plage. Les tests de l’ordonnanceur à horloge contrôlée utilisent GJS via `python3 -m unittest tests.test_scheduler`.

Les [mesures de latence de la version 0.4](../mesures/firefox-04.json) portent sur quatre séries alternées. Chaque mode repart d’un profil neuf et effectue deux visites consécutives. La page et l’image sont sur deux origines HTTPS locales. Un script retardé de 520 ms découvre l’image de 295 389 octets, servie à 500 000 octets/s. Au second passage, le chargement médian prend 1 296 ms en mode témoin et 701,5 ms avec Élan, soit 45,9 % de temps en moins. Le premier affichage médian prend respectivement 795 et 654,5 ms. Chaque visite transfère une seule image, vérifiée après décodage. Le gain de ce cas favorable vient du chevauchement des attentes. Il ne prédit pas les performances d’un site réel. L’essai `cdn-budget` vérifie qu’une image de 492 268 octets reste hors du préchargement tout en étant comptée dans la simulation à 768 Kio.

Les six essais `shared-control` et `shared` ont été analysés sans les pages de préparation. Le serveur local partage un budget de 500 000 octets/s (4 Mbit/s) entre l’image et ses plages. Les trois assemblages ont réussi, avec 29 290 octets lus sans être utilisés par essai. Les temps médians de chargement étaient de 3 180 ms en mode témoin et 3 203 ms avec Élan. Un écart aussi faible sur trois passages ne suffit pas à conclure à une différence reproductible. Cette simulation n’utilise pas la connexion Internet.

Les [mesures locales](../mesures/firefox-https.json) conservent les douze passages de comparaison sur Firefox 162. Avec le plafond de 768 Kio/s par requête, le temps complet médian est passé de 2 174 à 1 331 ms, et le premier affichage de 406 à 386 ms. Le serveur a envoyé environ 5,7 % d’octets en plus pour l’image. Sans ce plafond, le temps complet médian est passé de 401 à 427 ms. Ces résultats caractérisent le site de test local, avec trois passages par configuration. Ils ne permettent pas de prédire le débit Internet.
