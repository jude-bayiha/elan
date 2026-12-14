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

## Résultats historiques sur serveur local

Ces mesures illustrent les compromis observés lors du développement. Elles ne caractérisent pas les performances de la version courante sur le Web.

Les [six essais de la version 0.5](../mesures/firefox-05.json) chargent 20 images de 1,32 Mio sur un même serveur local, toutes demandées immédiatement. Seules les images 5 et 6 se trouvent à l’écran. Le serveur partage 500 000 octets/s entre tous les transferts d’un même essai. Les deux images ont été ciblées lors des trois passages actifs. Le délai médian des images visibles descend de 17,185 à 12,039 secondes. Le chargement complet passe de 55,642 à 56,000 secondes, avec 107 732 octets supplémentaires en médiane côté serveur. Ce scénario volontairement favorable à la priorisation ne permet pas de prévoir le gain sur un site particulier.

`gallery-small` vérifie que vingt petites images restent en chargement normal. `gallery-queue` vérifie que deux images plus lentes peuvent obtenir une plage après libération des créneaux. `gallery-tabs` teste le choix entre un onglet visible et un onglet masqué. Les essais `early-pause` et `mid-pause` vérifient le décodage après suspension avant les premiers octets et pendant une plage. Les tests de l’ordonnanceur à horloge contrôlée utilisent GJS via `python3 -m unittest tests.test_scheduler`.

Les [mesures de latence de la version 0.4](../mesures/firefox-04.json) portent sur quatre séries alternées. Chaque mode repart d’un profil neuf et effectue deux visites consécutives. La page et l’image sont sur deux origines HTTPS locales. Un script retardé de 520 ms découvre l’image de 295 389 octets, servie à 500 000 octets/s. Au second passage, le chargement médian prend 1 296 ms en mode témoin et 701,5 ms avec Élan, soit 45,9 % de temps en moins. Le premier affichage médian prend respectivement 795 et 654,5 ms. Chaque visite transfère une seule image, vérifiée après décodage. Le gain de ce cas favorable vient du chevauchement des attentes. Il ne prédit pas les performances d’un site réel. L’essai `cdn-budget` vérifie qu’une image de 492 268 octets reste hors du préchargement tout en étant comptée dans la simulation à 768 Kio.

Les six essais `shared-control` et `shared` ont été analysés sans les pages de préparation. Le serveur local partage un budget de 500 000 octets/s (4 Mbit/s) entre l’image et ses plages. Les trois assemblages ont réussi, avec 29 290 octets lus sans être utilisés par essai. Les temps médians de chargement étaient de 3 180 ms en mode témoin et 3 203 ms avec Élan. Un écart aussi faible sur trois passages ne suffit pas à conclure à une différence reproductible. Cette simulation n’utilise pas la connexion Internet.

Les [mesures locales](../mesures/firefox-https.json) conservent les douze passages de comparaison sur Firefox 162. Avec le plafond de 768 Kio/s par requête, le temps complet médian est passé de 2 174 à 1 331 ms, et le premier affichage de 406 à 386 ms. Le serveur a envoyé environ 5,7 % d’octets en plus pour l’image. Sans ce plafond, le temps complet médian est passé de 401 à 427 ms. Ces résultats caractérisent le site de test local, avec trois passages par configuration. Ils ne permettent pas de prédire le débit Internet.
