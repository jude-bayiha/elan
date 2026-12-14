# Firefox avec Élan

[Installer le moteur](../README.md#essayer-élan) · [Reproduire les essais](essais.md)

## Dans ton Firefox habituel

Une fois le moteur installé avec `./installer.py`, la commande facultative `./installer.py --profil-principal` prépare le profil utilisé par défaut par Firefox natif sous Linux. Elle ne ferme aucune fenêtre. Elle crée un ZIP dans le dossier des téléchargements, un raccourci d’activation et un journal de retrait privé. Elle ne remplace aucun fichier personnel.

1. Dans ton Firefox habituel, colle `about:debugging#/runtime/this-firefox` dans la barre d’adresse. Le raccourci **Activer Élan dans Firefox** cible aussi cette page.
2. Clique sur **Charger un module complémentaire temporaire…** et sélectionne **Elan-Firefox.zip** dans les téléchargements, sans le décompresser. Ce module de test peut observer et modifier le chargement de ressources sur les sites HTTP et HTTPS. Il est exclu de la navigation privée.
3. Recharge une page à tester et ouvre le panneau **Élan**. Le statut **Actif** confirme que le moteur local répond. Le compteur de fichiers assemblés indique si une image a réellement été traitée en parallèle.

Le module fonctionne dès son chargement. Firefox stable [exige une signature](https://support.mozilla.org/fr/kb/signature-modules-complementaires-firefox) pour le conserver après un redémarrage. Il faut alors répéter le [chargement temporaire](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/). Aucun accès de débogage externe n’est ouvert sur le profil habituel.

Un réglage indépendant autorise jusqu’à huit connexions persistantes par serveur HTTP/1.1 au **prochain démarrage normal** de ce profil. La préparation crée `user.js` avec ce seul réglage si ce fichier et toute personnalisation de cette préférence sont absents. Elle laisse à Firefox la gestion de `prefs.js`. Ce plafond ne multiplie pas le débit du Wi-Fi et ne change pas le nombre de connexions HTTP/2 ou HTTP/3.

Pour arrêter l’essai, retire Élan dans `about:debugging#/runtime/this-firefox` ou quitte Firefox. Pour retirer aussi le ZIP, le raccourci et le réglage de démarrage, lance `./installer.py --retirer-profil-principal`. Les fichiers modifiés depuis la préparation sont conservés. Si Firefox a déjà mémorisé la valeur 8 après un redémarrage, réinitialise `network.http.max-persistent-connections-per-server` dans `about:config` après le retrait. Le profil dédié et le téléchargeur restent disponibles.

## Dans une fenêtre isolée

Ouvre **Firefox avec Élan** dans le menu des applications, ou lance `./elan --firefox` après installation. Cette fenêtre utilise son propre profil avec son historique et ses cookies. Ce lanceur ne modifie pas le profil Firefox habituel.

## Lire les mesures et suspendre l’accélération

Clique sur l’icône verte à deux chevrons dans la barre de Firefox ou dans le menu des extensions. Le panneau indique la version, le délai avant le premier octet, le premier affichage, la fin du chargement initial, les préconnexions, les préchargements, les plages et les assemblages réussis. Le chiffre sur l’icône correspond aux assemblages réussis. Le volume visible est l’estimation donnée par la page. Les données masquées par le navigateur et les requêtes supplémentaires d’Élan n’y figurent pas. Ce n’est donc pas la consommation totale du Wi-Fi.

**Rendu** présente l’activité de la page actuelle. Le début du document, le premier contenu visible (FCP), la fin de l’analyse du HTML et la fin de `DOMContentLoaded` sont des étapes différentes. Le [LCP](https://developer.mozilla.org/en-US/docs/Web/API/LargestContentfulPaint) indique quand le navigateur a affiché le plus grand élément de contenu observé au moment du relevé. Sa valeur reste provisoire. Un tiret signale une mesure absente ou trop courte pour être distinguée.

Dans le tableau, **Total** compte les entrées de ressources observées. **Avant** compte celles commencées avant le premier affichage. **Durée** mesure le temps pendant lequel au moins une requête de la famille était en cours avant cet affichage. Si deux scripts se chargent entre 100 et 400 ms et entre 300 et 700 ms, pour un premier affichage à 600 ms, le tableau affiche 500 ms pour JavaScript. Une autre famille peut être active pendant les mêmes 500 ms. **Anticipé** compte les préchargements demandés par Élan. Survole une ligne pour voir le volume disponible et les tailles nulles.

**En cours / en file** indique, pour cet onglet, les images en cours de découpage et celles qui attendent une aide supplémentaire. Le compteur des images prioritaires concerne les images visibles choisies par Élan. **Reprises / mises en file** montre dans le bilan combien d’images ont finalement obtenu un créneau parmi celles qui ont attendu.

**Suspendre** coupe les préconnexions, les préchargements, les plages supplémentaires et l’enregistrement pour tous les onglets de ce profil. Recharge la page après un changement. La préférence HTTP/1.1 propre au profil reste en place.

## Journal local de Firefox

Élan 0.7.0 enregistre les mesures sur ce PC dès son chargement. Les pages déjà ouvertes avant son activation sont ignorées. Recharge-les pour les mesurer. Dans le panneau **Élan**, vérifie le statut sous **Journal local**. Décoche cette case pour garder l’accélération sans enregistrer de nouvelles mesures. La préférence est conservée dans le stockage de l’extension tant que Firefox le conserve. La navigation privée est exclue.

**Bilan local** résume les mesures disponibles au moment du clic. Les deux temps sont des médianes. Le nombre indiqué à côté de chaque mode compte les chargements dont la durée a été mesurée. Le bilan regroupe les profils utilisant le même moteur Linux. Un assemblage réussi signifie que l’extension a pu utiliser une partie de l’image obtenue en parallèle. À lui seul, il ne prouve pas un gain de temps.

Pour tester sur une liaison lente, choisis quelques pages représentatives. Dans chaque mode, visite deux fois la même page dans le même onglet et relève les temps au deuxième passage. Alterne l’ordre des modes sur plusieurs séries. Le premier passage permet à Élan de repérer les fichiers utiles. Changer de mode efface cet apprentissage. Le mode témoin mesure sans ajouter de plages, de préchargements ou de préconnexions. Le contenu des sites, le cache et le réseau peuvent changer. Le bilan regroupe tous les passages sans identifier les sites.

Les lignes de page et d’image passent au schéma 5. Dès la première de ces lignes, le bilan sépare les anciennes mesures et les laisse sur disque. Les lignes de démarrage restent au format initial. Le journal peut conserver en mémoire jusqu’à 64 événements en attendant le démarrage du moteur. Les requêtes du navigateur n’attendent aucune écriture sur disque.

Depuis le dossier du projet, `./elan --stats` affiche le chemin, les médianes, le 90e centile (p90), les nombres d’échantillons, les octets et les motifs de repli. `./elan --effacer-journal` supprime les deux fichiers de mesures. Désactive d’abord l’enregistrement si tu veux qu’ils restent absents.

Le moteur écrit une ligne JSON par événement dans `~/.local/state/io.elan.Download/navigation.jsonl`, ou dans `$XDG_STATE_HOME/io.elan.Download/` si cette variable contient un chemin absolu. Le dossier est privé (0700), les fichiers sont accessibles au seul propriétaire (0600). Dès que la ligne suivante ferait dépasser 2 Mio, le fichier courant devient `navigation.1.jsonl` et remplace la génération précédente. Les fichiers restent sur le disque après la fermeture de Firefox. Il n’y a pas d’envoi distant du journal.

Chaque ligne contient une version de schéma, un horodatage UTC et un type. L’identifiant aléatoire `page` relie une tentative à un seul chargement et change au prochain chargement. Les lignes ne contiennent ni URL, ni domaine, ni titre, ni identifiant d’onglet, ni cookie, ni ETag, ni contenu. Les heures et volumes restent des données personnelles à conserver localement.

| Type | Données et interprétation |
| --- | --- |
| `demarrage` | Connexion au moteur ou réactivation du journal. |
| `page` | Mode, premier octet (`ttfb_ms`), premier contenu visible (`fcp_ms`), fin du chargement initial (`charge_ms`), DNS, connexion, attente de la réponse, volumes et compteurs. Une navigation interrompue peut manquer. |
| `image` | Résultat, origine externe ou locale à la page, durée depuis les en-têtes, taille attendue, octets initiaux, octets de la sonde, plages, octets lus et insérés, éventuelle pause automatique après assemblage. |

**Lire le rendu dans le schéma 5**

- Le champ `rendu` distingue la durée du transfert principal (`html_ms`) et son volume visible (`html_octets`). Si les bornes de navigation coïncident, Élan estime la durée entre [le début de réponse](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onResponseStarted) et [la fin de la requête](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/onCompleted). La mesure peut inclure le délai de notification du navigateur.
- `interactif_ms`, `dom_ms` et `lcp_ms` sont des instants depuis le début de navigation. Élan relève les données environ 120 ms après l’événement `load`. Un contenu affiché ensuite peut manquer. Les mesures d’affichage postérieures au premier masquage de l’onglet sont ignorées.
- `familles` sépare le CSS, le JavaScript, les polices, les images, les requêtes de données et le reste. Chaque groupe donne `nombre`, `avant`, `actif_ms`, la dernière fin observée (`fin_ms`), `octets`, `inconnues` et `anticipes`. Le classement utilise [l’initiateur](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceResourceTiming/initiatorType), les éléments de la page, le type de contenu et le suffixe du fichier. Il reste approximatif. Le relevé conserve au plus 2 048 entrées, sans vider le tampon de la page. `tronque` signale que cette limite a écarté des entrées. Le navigateur peut en omettre d’autres.
- `actif_ms` inclut les files d’attente et les délais du serveur. Une requête en cours avant le premier affichage ne bloque pas forcément celui-ci. Les durées de téléchargement des scripts ne mesurent pas leur exécution. Le bilan exclut de cette médiane les pages sans FCP ou sans requête de la famille. Les scripts en ligne ne déclenchent aucune entrée de transfert.
- `attentes_rendu` compte les images pour lesquelles Élan a différé son aide en raison du document ou de ses dépendances. `attente_rendu` précise cette décision lorsqu’une tentative d’image est enregistrée. Le flux initial reste disponible.

**Lire la couverture des images depuis le schéma 4**

- **Admissibles / examinées** indique combien de requêtes d’images ont passé les vérifications techniques avant l’ordonnancement. Le dénominateur compte les requêtes GET HTTP et HTTPS observées dans le document principal, en mode actif, jusqu’au relevé initial. Une même image peut faire l’objet de plusieurs requêtes. Les demandes du chemin exact `/favicon.ico` ont leur propre compteur `icones`.
- `nouvelles_admissions` compte les requêtes qui ne passaient pas les critères de la version 0.5. Une ligne image les signale par `nouvelle_admission`. Le bilan en ligne de commande donne aussi le nombre d’assemblages correspondant à ces nouvelles possibilités. Une image admissible peut rester sur son flux normal si le téléchargement est rapide, si la file est pleine ou si le serveur est en pause. Des tentatives tardives peuvent arriver après le relevé de la page.
- `exclusions` attribue un seul motif principal à chaque requête écartée. `motifs_secondaires` compte les autres obstacles détectés à la même étape. Les deux totaux se recoupent. Par exemple, un cookie et une signature donnent une seule exclusion principale et un motif secondaire. Si les en-têtes de départ interdisent une intervention, Élan arrête l’analyse de cette requête. Il ne cherche pas à découvrir les caractéristiques d’un contenu privé.
- Le module et le moteur emploient des codes fixes. `./elan --stats` les traduit en français. Les anciens motifs génériques restent lisibles dans leur schéma d’origine. Il est impossible de reconstituer après coup les détails absents de ces lignes.

Le schéma 3 ajoute les compteurs `mises_en_file`, `reprises` et `prioritaires` par chargement. Une ligne image contient aussi le délai depuis la fin de la sonde (`file_ms`) et le classement au moment de la décision (`prioritaire`). Les fichiers restés sur leur flux initial sans créneau sont comptés dans les exclusions de la page. Une image mise en file ne compte qu’une fois, même si son rang change.

`images_visibles_ms` donne le dernier événement `load` observé parmi les images présentes dans la fenêtre au relevé initial. Au relevé, Élan examine jusqu’à 320 éléments parmi les images, les scripts externes et les feuilles de style. Pendant le chargement, le classement des images se limite aux 160 premières. La valeur est omise des médianes si la page a été masquée ou si aucun événement n’est disponible. Un défilement change les éléments pris en compte. Cette durée indique la disponibilité des images, sans mesurer l’instant exact où les pixels sont peints. Les arrière-plans CSS et les contenus de sous-cadres sont hors mesure.

Les temps nuls du premier octet, du premier affichage et du chargement complet sont ignorés dans les médianes. DNS, connexion et attente peuvent réellement valoir zéro. Une page passée en arrière-plan est signalée par `onglet_masque`. Le premier affichage est écarté s’il intervient après le masquage. `preconnexions` et `prechargements` comptent les demandes faites à Firefox. `retrouves` compte les ressources préchargées qui figurent parmi les éléments observés lors du relevé. Une police préchargée n’est pas comptée comme retrouvée, car sa seule présence dans la chronologie ne prouve pas son utilisation. Cette correspondance ne garantit ni une réutilisation effective ni un gain de temps. Les requêtes d’images externes sont comptées en mode actif.

Les exclusions sont comptées par motif pour les requêtes d’images examinées jusqu’au relevé initial. Les ressources dont la [taille de transfert](https://developer.mozilla.org/fr/docs/Web/API/PerformanceResourceTiming/transferSize) est nulle peuvent être en cache ou masquées par le navigateur. Les octets de plages non utilisés sont la différence entre `octets_lus` et `octets_inseres`. Ce total exclut les en-têtes et les octets déjà en transit mais jamais lus par Élan. Il ne mesure pas toute la consommation de la ligne.

Pour actualiser une installation existante, lancer `./installer.py` puis `./installer.py --actualiser-module`. La deuxième commande vérifie que le ZIP précédemment préparé est intact. Retire ensuite l’ancienne version temporaire et charge le ZIP actualisé depuis `about:debugging#/runtime/this-firefox`. Aucun redémarrage du navigateur n’est nécessaire.

## Ce qui change pendant la navigation

Le compteur **Admissibles / examinées** concerne uniquement les requêtes d’images. Il peut rester à zéro alors qu’Élan prépare une connexion ou anticipe une feuille de style.

| Ressource | Intervention d’Élan 0.7 |
| --- | --- |
| Document HTML | Mesure la réponse et la progression de l’analyse. Diffère brièvement les requêtes supplémentaires d’images pour laisser avancer le document. |
| CSS | Donne la priorité aux feuilles de style publiques découvertes tardivement. |
| Polices | Protège leur chargement. Peut anticiper une police externe après deux visites consécutives qui l’ont réellement redemandée au serveur. |
| JavaScript | Peut anticiper un script classique public. Firefox exécute le script selon les instructions du site. |
| Images | Peut préparer une connexion, précharger une ressource ou compléter une image publique par plages. |
| Données et autres ressources | Mesure notamment les appels Fetch et XHR. Firefox garde la main sur les transferts. |

- Firefox reste responsable des connexions et du chiffrement. Le profil dédié autorise jusqu’à huit connexions persistantes par serveur en HTTP/1.1. En HTTP/2 et HTTP/3, plusieurs requêtes peuvent partager une seule connexion.
- Sur le même site dans le même onglet, Élan peut demander à Firefox de [préparer une connexion](https://developer.mozilla.org/fr/docs/Web/HTML/Reference/Attributes/rel/preconnect) vers deux origines HTTPS externes au maximum. Elles doivent avoir déjà fourni une ressource admissible. Le navigateur peut ignorer l’indication. Aucune page liée n’est téléchargée par anticipation.
- Sur le même chemin sans paramètres, il peut aussi précharger jusqu’à trois fichiers pour un total annoncé de 384 Kio au maximum. Il choisit d’abord les styles, puis au plus une police et un script, puis les images. Il privilégie les ressources dont la découverte a pris au moins 80 ms après le premier octet et conserve les préchargements retrouvés. Les images hors écran, différées et adaptatives sont écartées. Les indications sont propres à l’onglet et expirent au bout de dix minutes. L’anticipation est désactivée si la page est masquée au démarrage ou si le navigateur signale une économie de données.
- Une police ou un script doit provenir d’une autre origine HTTPS, être explicitement public (`Cache-Control: public`), être partageable avec toutes les origines et avoir une taille connue. Aucun cookie ni en-tête de session reconnu ne doit accompagner la requête. Une police en mémoire ne justifie pas un nouveau transfert. Après un préchargement de police, Élan attend de nouvelles observations avant de recommencer.
- Pour le JavaScript, Élan retient des scripts classiques externes en mode anonyme demandés avant la fin de `DOMContentLoaded`. Il écarte notamment les modules, les scripts asynchrones, ceux de faible priorité et ceux avec `integrity`, `nonce` ou une politique de référent explicite. Une [indication de préchargement](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/rel/preload) invite Firefox à récupérer le fichier plus tôt. Élan n’insère aucun script et ne réécrit ni le code ni le HTML reçu. Le site peut avoir changé entre les visites, ce qui peut rendre le transfert inutile.
- Pour les requêtes externes, la page et la ressource doivent être en HTTPS. Le préchargement ou le découpage d’une image externe exige un partage public explicite (`Access-Control-Allow-Origin: *`) sans autorisation d’identifiants. Le préchargement externe exige aussi que l’élément de la page utilise le mode anonyme. Sans cette autorisation de partage, seule une préconnexion est envisagée.
- Le découpage concerne les images JPEG, PNG, WebP, AVIF et GIF de 512 Kio à 16 Mio. Il exige des plages HTTP, un ETag fort, une taille connue et un cache compatible. Les requêtes avec cookie, autorisation, en-tête de session reconnu ou plage existante restent sur le flux initial. Une réponse privée, une pièce jointe ou une réponse posant un cookie est écartée.
- Pour les nouvelles admissions, Élan exige la directive de cache `public`. Sur HTTPS, les [règles de sélection](../firefox/policy.js) acceptent certains réglages numériques, de format et de recadrage, par exemple `?w=720&fit=cover&auto=format,compress`, et les numéros de version courts comme `?v=1.2.3`. Un paramètre inconnu, signé, encodé, répété ou de forme inattendue ferme cette possibilité. Pour les liens avec paramètres, seuls les fichiers externes publics, partagés et chargés en mode anonyme peuvent être préchargés.
- Une revalidation HTTPS avec `If-None-Match` ou `If-Modified-Since` peut fournir une nouvelle réponse publique complète de statut 200. Si le cache est confirmé, aucune plage ne part. Selon le moment où Firefox ajoute ces en-têtes, l’extension peut ne pas les voir. Le compteur des nouvelles admissions ne tient compte que des critères qu’elle a effectivement observés. Avec `Vary: Accept`, Élan admet une liste limitée de formats d’image et transmet le même en-tête `Accept` aux requêtes de plage. Les autres variations, hormis `Accept-Encoding`, restent exclues.
- Sous 1 Mio, Élan attend au moins 160 ms et 32 Kio. Il n’envisage une plage que si le débit observé laisse prévoir au moins 1,2 seconde pour le fichier entier. Ce seuil expérimental doit être évalué en conditions réelles.
- Firefox livre le début du fichier immédiatement. Élan observe au moins 32 Kio et 96 ms du flux normal. Si plus du quart est déjà arrivé avant la décision, il renonce aux plages. Le moteur Python prépare et vérifie les bornes restantes via la messagerie native. Il ne reçoit ni URL, ni cookies, ni corps de fichiers. Les plages partent depuis Firefox, sans identifiants, sans référent et sans suivre de redirection. Élan vérifie aussi le type et les directives de cache des fragments, ainsi que le partage explicite pour les images externes.
- Si la vérification échoue, Firefox garde le flux initial. Élan évite les nouveaux essais de découpage pendant deux minutes pour ce couple site et serveur. Après assemblage, une progression estimée inférieure à 12 % par rapport au débit initial ou plus de 15 % du fichier lus en double déclenche une pause de cinq minutes. Cette estimation sert à freiner les tentatives. Elle ne mesure pas le temps réellement gagné.
- Les requêtes supplémentaires peuvent transférer des octets en double. Le gain dépend du serveur et de la connexion. Les documents HTML, les scripts, les téléchargements de pièces jointes et les vidéos en continu ne sont pas découpés. Pour un lien direct vers une archive, utilise le téléchargeur de fichiers Élan.

## Comment Élan distribue les transferts supplémentaires

Firefox garde la main sur les requêtes initiales, y compris celles qui progressent pendant l’attente. Le [filtre de réponse](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/webRequest/filterResponseData) relaie les octets reçus. L’[ordonnanceur](../firefox/scheduler.js) classe les aides au découpage des images éligibles. Il peut en suivre 12 par onglet et 32 au total, sondes et transferts actifs compris. Au-delà, Firefox poursuit normalement.

- Le classement utilise la position à l’écran, la visibilité du document et la priorité haute demandée par le site. Pour les candidats en attente, Élan relit la position environ toutes les 240 ms. À priorité égale, il favorise les onglets sans transfert actif, puis les moins récemment servis. Au sein d’un onglet, il tient compte du volume restant et de l’ancienneté.
- Les images hors écran attendent au moins 400 ms et les onglets masqués 700 ms avant de pouvoir obtenir une plage. Élan peut différer son aide jusqu’à 450 ms après la sonde quand un document principal au premier plan est encore en transfert, ou quand un style, une police ou un script est en cours dans l’onglet concerné. Pour le document, la protection entre onglets est limitée aux 1 800 premières millisecondes de la requête. Les styles passent aussi en premier dans le budget de préchargement.
- L’attente s’arrête après 2,5 secondes, quand le flux d’origine a dépassé un quart du fichier, ou si le serveur entre en temporisation. Un changement de page ou la fermeture d’un onglet annule ses aides. Le mode témoin et la suspension vident la file.
- Le plafond commun vaut une plage supplémentaire sous environ 3 Mbit/s observés, deux au-dessus. Une image seule d’au moins 6 Mio peut obtenir les deux plages dès 9,6 Mbit/s. En cas de concurrence, chaque nouvelle admission reçoit au plus une plage. Les transferts déjà commencés conservent leur réservation. Après un assemblage peu efficace, Élan limite les nouvelles admissions à une plage pendant 15 secondes, en plus de la pause propre au serveur.
- Le débit est estimé à partir des flux éligibles observés. Il varie avec les serveurs et les autres applications. Accélérer une image visible peut retarder la fin du chargement des autres images. Le bilan permet de comparer les deux durées.

## Vérifier si 384 Kio suffisent

Ce plafond porte uniquement sur l’anticipation des styles, des polices, des scripts et des images. Il ne limite ni la taille de la page, ni les téléchargements ordinaires, ni la segmentation. À 4 Mbit/s, 384 Kio demandent au minimum 0,79 s de transfert si la ligne y est entièrement consacrée. Un préchargement inutile peut retarder les autres fichiers.

**Bilan local** indique le nombre de fichiers écartés par le plafond et combien auraient tenu à 768 Kio. Cette simulation garde les fichiers déjà retenus et la limite de trois. Elle ne provoque aucun téléchargement. Le journal précise par page le volume retenu pour une prochaine visite (`octets_retenus`), le nombre et le volume annoncés des fichiers écartés (`hors_budget`, `octets_hors_budget`) et les ajouts possibles (`supplement_768`). Ces compteurs portent sur les candidats vus lors de la visite actuelle. Ils ne prédisent ni la prochaine visite ni le temps gagné.

## Installation et isolation

La commande `./installer.py` ajoute **Firefox avec Élan** si la commande Firefox est disponible. Le lanceur a été testé avec Firefox 162 natif sous Linux. Il utilise la commande Mozilla de chargement temporaire d’extension, sur une socket Unix dans un répertoire privé supprimée au démarrage, sans port TCP de débogage. L’extension expérimentale n’est pas signée. Elle est chargée à chaque démarrage via ce lanceur. Un redémarrage interne de Firefox peut nécessiter de rouvrir le lanceur. Ne teste pas ce prototype avec des données sensibles.

La déclaration de messagerie native dans `~/.mozilla/native-messaging-hosts/io.elan.navigation.json` n’autorise que l’identifiant de l’extension Élan. Le lanceur et le profil sont placés dans le répertoire de données utilisateur d’Élan. Aucun certificat, proxy ou service de démarrage n’est installé sur le système.

Pour retirer toute l’intégration Firefox, y compris la préparation du profil habituel, exécute `./installer.py --retirer-firefox`. Le téléchargeur et le contenu du profil dédié sont conservés.
