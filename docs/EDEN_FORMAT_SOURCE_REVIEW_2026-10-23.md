# Revue source : support des formats, distincte de F01–F06

**23 octobre 2026 — branche unique `dev/ps5-sparse-jit`.**

L'ancien instantané de couverture affichait 493 sources maintenues.
L'arbre Git actuel comporte **504 fichiers C/C++/en-têtes** dans
`headless/`, `src/` et `vendor/encore-active/`. Les onze sources
supplémentaires sont précisément dix unités de sélection/lecture de
conteneurs (ci-dessous) et
`headless/prosperoeden/pe/ui/case_media_selection.hpp` (interface UI
distincte). La revue physique de ces chemins évite d'en faire une
fausse dette d'optimisation JIT/GPU.

## Dix unités nouvelles de lecture/chargement

| Source | Git blob exact | Rôle et portée |
| --- | --- | --- |
| `headless/game_files.h` | `9729ca93a48713c39aadd80e41398cb977ec261b` | Neuf extensions historiques + `.nup` uniquement derrière le garde P5; ExeFS inchangé, aucune validation GPU |
| `headless/ncz.cpp` | `7deff2ea1a82574b9e756ad9c2f0d869aa94612b` | Adaptateur de lecture NCZ et cache, sélectionné par CMake |
| `headless/ncz.h` | `85ced3460d83be2a8011f189c0df406b4dd32b8c` | Décompression NCZ, limites et protection du cache |
| `headless/ncz_check.cpp` | `65c9e5f4eb3625140add52ced2ea82e66bd224ab` | Harnais de vérification hôte; jamais un composant de rendu |
| `headless/ncz_vfs.h` | `176d89e5d385fe140211350ab4c20a38f1f496bd` | Pont VirtualFile utilisé par les sources NCZ maintenues |
| `vendor/encore-active/eden-core/src/core/file_sys/card_image.cpp` | `f843e7f9c977b509368e71eb6356066c1a5e0c50` | Lecteur de partition cartouche NCZ, source maintenue sélectionnée |
| `vendor/encore-active/eden-core/src/core/file_sys/registered_cache.cpp` | `618ff99d2121741c190a9fd3ae8d0fd45f7eb9fe` | Détection NSZ/XCZ des contenus enregistrés |
| `vendor/encore-active/eden-core/src/core/file_sys/submission_package.cpp` | `29a46a6024cad1e867ac450a0bd651bebc1f0b29` | Ouverture NCZ comme archive de contenu d'un package |
| `vendor/encore-active/eden-core/src/core/loader/loader.cpp` | `7943b817dfa8118b150c4970d6513ec179262af0` | Routage des extensions au chargeur natif et NAX |
| `vendor/encore-active/eden-core/src/core/loader/nsp.cpp` | `b56195d24778a849bb768d463fdf4ceef3d5c33f` | Détection des membres NCZ d'un NSP/NSZ |

## Garanties et limites

- Les cinq sources complètes `vendor/encore-active/eden-core/src/core/`
  ont une reproduction octet à octet depuis les sources Eden épinglées,
  vérifiée par `tools/check-encore-ncz-sources.py`, y compris le
  correctif NAX du routeur. `headless/CMakeLists.txt` les sélectionne à
  la place de leur traduction épinglée.
- `headless/ncz.cpp` est sélectionné par CMake. `ncz.h` et
  `ncz_vfs.h` sont des en-têtes de l'adaptateur et des lecteurs NCZ.
  `ncz_check.cpp` est un **test hôte uniquement**. Les preuves sont
  `tools/check-ncz.py`, `tools/check-encore-ncz-sources.py` et
  `tools/check-exefs-directory-host.py`.
- `game_files.h` borne les types de conteneurs et refuse les layouts
  ExeFS traversant des répertoires. Le chargeur natif décide finalement
  si le fichier sélectionné est réellement exécutable.
- La compression/décompression NCZ peut devenir un coût d'I/O pour un
  titre NSZ/XCZ, mais **les anciens essais FC27 en conteneurs classiques
  ne démontrent aucune contribution de ces sources aux saccades**.
  Aucun cache GPU, shader, commande Vulkan, boucle HID ou JIT n'est
  modifié par l'inscription de cette revue.
- L'inscription dans le registre signale `format_feature_source_integrated`,
  **jamais FPS optimisé**. Les empreintes ci-dessus sont contrôlées en CI
  et toute modification forcera un réexamen.
- Le nombre des six objectifs F01–F06 clôturés demeure **0/6** ;
  aucune preuve console n'est créée ici. La source UI supplémentaire
  reste dans le périmètre UI, sans être comptée parmi les dix unités
  moteur revues.

Références : `docs/CONTENT_FORMAT_MATRIX_2026-10-23.md` et
`docs/FC27_EXIT_GATES_2026-10-22.md`.

## Revue complémentaire du 31 octobre 2026

Les deux sources ci-dessus ont été revues et leurs blobs repinnés suite à
l'intégration des layouts extraits/paquetés. `game_files.h` conserve le rôle
de sélection à froid ; `registered_cache.cpp` conserve le support NCZ
avec un second écart strictement audité : ne pas traverser les arbres
`romfs`/`exefs` extraits lors du scan NSP/XCI d'updates/DLC.
Les correspondances source attendues sont vérifiées dans
`tools/check-encore-ncz-sources.py`. Le détail des huit propriétaires
modifiés et leurs risques figure dans
[`FLEXIBLE_LAYOUT_INTEGRATION_SOURCE_REVIEW_2026-10-31.md`](FLEXIBLE_LAYOUT_INTEGRATION_SOURCE_REVIEW_2026-10-31.md).
Aucune validation console ou clôture d'optimisation F01–F07 n'est déduite.

### 31 October — flexible package add-on folders

The selector now discovers NSP/NSZ/XCI/XCZ add-ons in arbitrarily named
nested wrapper directories (e.g. `custom/extensions/bonus.nsp`), not only
under literal `updates/` or `dlc/`. It never regards the selected
base package as add-on content, rejects symlinks and does not recurse
into extracted RomFS/ExeFS payloads. The detected paths are passed to
the metadata-aware native content provider. Host source regression is
tracked by `tools/check-exefs-directory-host.py`; see
`docs/FLEXIBLE_LAYOUT_INTEGRATION_SOURCE_REVIEW_2026-10-31.md`.

A mixed title folder with exactly one XCI/XCZ and other NSP/NSZ content
selects the unique card image as its base. Multiple candidate card images
or anonymous NSP-only mixtures still fail closed rather than guessing.

## Addendum 2026-11-01 — ExeFS-first identification

The loader's reviewed source is now blob `7943b817dfa8118b150c4970d6513ec179262af0`. The exact source-owner gate reconstructs the maintained file from pinned Eden, plus existing NSZ/XCZ and NAX handling, and the explicitly reviewed first-choice `AppLoader_DeconstructedRomDirectory` for a file named `main` that actually belongs to a valid ExeFS directory. Standalone NSO files continue through the generic NSO detector. This avoids treating an extracted program with `main.npdm`, `rtld` and `sdk` as an isolated `main` NSO; no claim is made that Bananza gameplay boots or that Switch 2 emulation is complete.

### Revue complémentaire du 3 novembre 2026 — ExeFS mixte

Le nouvel objet `headless/game_files.h` (`dd89d9f9c5c0cde824f41889918f665275c05bdc`) ne modifie que trois sélections d'`exefs`/`base` : reconnaissance insensible à la casse des noms de répertoires exacts (`ExeFS`, `BASE`), sans accepter des préfixes ou les répertoires de mise à jour/DLC comme titres de base. Les contrôles des segments, erreurs de système de fichiers et liens symboliques restent inchangés; `tools/check-exefs-directory-host.py` est le témoin hôte. Cet inventaire reste distinct d'une preuve de lancement PS5.

### Revue complémentaire du 3 novembre 2026 — sélection NUP strictement P5

L'objet source `headless/game_files.h` (`0432c4c2651b2af22343f1401751b3222e30cdc4`) ajoute seulement `IsNupFile()` et ses appels dans `IsGameFile`, `IsNestedGameFileSelection` et `FindNestedGamePackage`. Sans définition de compilation `EDEN_NUP_V1_RUNTIME`, `IsNupFile` renvoie **toujours false** : les neuf extensions historiques conservent leur comportement. En P5 uniquement, les chemins `.nup` deviennent candidats, mais la validation de signature, du VFS et du chargeur reste distincte. Le gate CMake est OFF par défaut et interdit en `EDEN_FINAL_RELEASE_PROFILE`; voir `tools/check-nup-v1-runtime-cmake.py` et `tools/check-nup-v1-game-discovery.py`. Les chemins updates/DLC, symlinks, ExeFS, classement et contrôles de niveaux n'ont pas été modifiés par cette révision. La qualification du sélecteur n'est **pas** une preuve d'exécution d'un jeu NUP sur PS5.

### Revue du 3 novembre — sélections enregistrées d'updates/DLC

Le blob `headless/game_files.h` `d292275239472a9df01205ceabbcd96a2e6a2877` applique désormais **la même exclusion** de noms réservés aux packages rencontrés lors de la découverte et aux chemins de titre déjà enregistrés. Les stems exacts update/patch/DLC/AOC/addon et leurs variantes avec suffixe `_` ou `-` sont refusés comme *base*; les noms de conteneurs AOC/patch sont aussi écartés des racines extraites. Les packages réels sont toujours classés via leurs métadonnées par le provider AoC; aucun routage de DLC n'est supprimé. Un fichier caché `.nsp` ou `.xci` ne peut pas être sélectionné depuis un ancien cache. Les tests hôte `tools/check-exefs-directory-host.py` couvrent la découverte et une sélection persistée, sans changement du chemin NS1 normal, du lecteur NUP P5 ou de la console.

### Revue supplémentaire du 3 novembre 2026 — parcours ExeFS borné

Nouvel objet `headless/game_files.h` : `fe8bc387c8d539ea8c909c6e0ae9a1c6c497844e`. La recherche de l'ExeFS extrait accepte les chemins canoniques `base/Base/BASE` × `exefs/ExeFS/EXEFS` seulement après vérification de chaque composant sans symlink et des fichiers `main`/`main.npdm`. Les dossiers non canoniques restent pris en charge par la recherche récursive existante, désormais bornée à **512 entrées examinées par dossier et 128 sous-dossiers**, refusant un résultat partiel plutôt que d'exposer un candidat dépendant de l'ordre des entrées. Le test hôte `tools/check-exefs-directory-host.py` crée de véritables dossiers contenant plus de 512 fichiers pour vérifier le maintien du chemin standard et le refus du parcours partiel. Aucun changement au moteur Vulkan/JIT, aux formats NUP P5, ni aux workflows PS5.

### Révision du 3 novembre 2026 — scan des packages complet et borné

Nouvel objet Git `headless/game_files.h` : `34335ce9b32f19a6a84f35cc9ab35b2197b3ec05`. `FindNestedGamePackage` refuse un résultat si le parcours a été interrompu par erreur ou après **512 entrées** examinées dans un répertoire ; le compteur global de 128 répertoires et celui de 64 packages sont également fail-closed. Le précédent arrêt après 128 entrées pouvait retenir une liste **partielle** et masquer un deuxième candidat selon l'ordre des fichiers. Les nouveaux tests hôte vérifient la découverte d'un `base.xci` parmi 140 ressources et le refus de sélection parmi 516 ressources lorsque le parcours ne peut être exhaustif. Le chemin ExeFS, les protections de symlinks, la séparation updates/DLC, le moteur NS1 et le garde NUP P5 restent inchangés.

### Re-revue P3.4 du 3 novembre — fail-closed en profondeur et permissions

Source actuelle : `headless/game_files.h` blob Git `a478384917d04ffe6ed62f5cd7e14dbf5f803d20`, correction `3f76cc9`. La découverte `FindAddOnContentDirectories` renvoyait un sous-ensemble de DLC si une branche dépassait la profondeur cinq ou si `skip_permission_denied` masquait un dossier. Le scan signale désormais `incomplete` à la première branche inaccessible ou hors profondeur et refuse toute liste partielle. Le cas profond et la limite autorisée sont exercés dans `tools/check-nup-v1-game-discovery.py` (`d92dbc8`), en mode NUP OFF et ON (ON réservé P5). Les limites de profondeur et de volume restent appliquées ; aucune extension opportuniste, aucun traitement de jeu individuel. **Source relue, exécution de la suite C++ complète encore à confirmer ; ni release ni rendu PS5.**

### Re-revue P3.4 du 3 novembre — état explicite du scanner DLC

Blob actuel `headless/game_files.h` : `f65c78ff3f666ce920763dcd9e8676058184e07d` (source `a2a80ce`). L'API `FindAddOnContentDirectories(title_root, bool* scan_complete = nullptr)` reste compatible avec les appels historiques, et publie désormais un état explicite séparant **vide valide** et **arborescence incomplète**. Le booléen est réinitialisé à `false` dès l'entrée ; il devient `true` uniquement après un parcours complet, trié et dédupliqué. Il reste `false` sur un titre invalide, une profondeur dépassée, une erreur du filesystem ou un quota atteint. Il n'y a aucune suppression de découverte pour les appels existants ; la distinction est exploitée dans `metadata_bridge.cpp` et `main.cpp`. La fixture `tools/check-nup-v1-game-discovery.py` couvre un titre normal, un titre vide valide, une racine absente et une profondeur trop grande en configurations NUP OFF/ON. Ces changements n'activent pas le lecteur NUP en production, ne touchent pas les formats NS1 et ne démontrent pas le runtime console. Exécution hôte complète sur le nouveau couple SHA encore à qualifier.

### Re-revue P3.4 du 3 novembre — retrait d'une entrée pendant le scan

Source `headless/game_files.h` blob `9729ca93a48713c39aadd80e41398cb977ec261b` (commit `5457de8`). Le parcours de conteneurs updates/DLC ne traite plus `ENOENT` ou `ENOTDIR` sur une entrée déjà fournie par `directory_iterator` comme un retrait sûr : ce cas indique que la bibliothèque change pendant l'inventaire. Tout échec de `symlink_status` marque maintenant le scan `incomplete` et interdit au caller de publier une liste tronquée. Les fichiers/symlinks correctement catégorisés restent ignorés comme avant ; aucune nouvelle extension ni activation NUP de production. `tools/check-nup-v1-game-discovery.py` enregistre cette exigence en plus des scénarios C++ NUP OFF/ON. Tests hôte complets toujours à qualifier au couple SHA courant.


### Revue P1.1/P3.4 du 4 novembre 2026 — dossiers préfixés et titres de base

| Source | Blob actuel vérifié | Portée de la relecture |
| --- | --- | --- |
| `headless/game_files.h` | `9fd32a34218d66a2fd8f55d29b2f8640f2c07394` | Exclusion cohérente des chemins `update_*`, `patch-*`, `DLC_*`, `aoc-*` dans le scanner ExeFS, la découverte des packages imbriqués et les sélections persistées ; les titres légitimes `updateable` restent admis |

Les variantes de dossiers portant un préfixe d'add-on n'étaient
auparavant exclues que lorsqu'elles correspondaient exactement à
`updates`, `dlc` ou `aoc`. Un seul paquet placé sous
`DLC_v2/game.xci`, ou un ExeFS sous `update_450/exefs/main`,
pouvait donc apparaître comme base lorsque ses métadonnées étaient
insuffisantes. La correction réutilise le prédicat de nom réservé
déjà testé pour les *fichiers* de packages, sans changer le nombre de
niveaux, les contrôles des liens symboliques, les formats reconnus,
ni l'extraction/montage des DLC par leur propriétaire natif.

Le harnais `tools/check-exefs-directory-host.py` compile le vrai
`game_files.h` et le validateur `ValidRomFilename`, en O0/O2 avec
UBSan, et exerce les chemins conservés et refusés. Contrôle sur macOS
avec les pilotes `clang++` et `g++` du CLT (deux alias Apple Clang,
pas une preuve GCC indépendante). Aucun build ni gameplay PS5.


### 3 décembre 2026 — propriétaire NSP et métadonnées Control facultatives

Vendor `2e2f8e6d1d42a24e77493d5bcf1a4fbcb0cfb6c3`, `encore-active/eden/src/core/loader/nsp.cpp` : le loader Program NCA n'est plus conditionné par la présence d'un Control NCA valide. Les délégués RomFS, banner, logo et modules refusent explicitement l'absence de loader secondaire ; la validation du programme demeure obligatoire. Même omission dans Eden figé et Lichii `562f4cd57b5b6deec2e45e1e7c3e37db837cc7e1`. Témoin local C++ (constructeur et ReadRomFS extraits, objets simulés) : GCC/Clang O0/O2 UBSan, ancien 4/4 échecs, nouveau 4/4 réussites. Contrôle NCZ historique maintenu par inversion exacte du seul delta. Aucune exécution intégrée ni validation PS5 de ce correctif à ce stade.


### 3 décembre 2026 — initialisation du NSO autonome

Vendor `fcfb05e6f3a73dd2f4dc6a5145c23328e77af112`, `encore-active/eden/src/core/loader/nso.cpp` : le point d'entrée autonome `Load` effectue la passe layout de `LoadModule`, vérifie une taille positive alignée, initialise KProcess avec le profil NS1 par défaut et l'ASLR aligné déjà utilisé par ExeFS, puis matérialise les segments. NS2 reste déterminée par les métadonnées ExeFS/NPDM, jamais par ZBIC ou l'extension. Eden et Lichii `562f4cd57b5b6deec2e45e1e7c3e37db837cc7e1` omettaient cette initialisation. Témoin local de la fonction `Load` exacte (FNV-1a `5f6a4137` → `777db47a`, KProcess et LoadModule simulés) : GCC/Clang O0/O2 UBSan, ancien 4/4 échecs, nouveau 4/4 réussites. Cas négatifs : fichier absent, taille absente/nulle/non alignée, échec KProcess, échec chargement, double chargement. Le contrôle historique G15 conserve l'oracle et les deltas exacts. Pas d'exécution NSO intégrée ou PS5 démontrée.


### 3 décembre 2026 — lecture KIP1 / BLZ

Vendor `28668a5b0c47bf6a61390ab8f502d563a2b76f04`, propriétaire `encore-active/eden/src/core/file_sys/kernel_executable.cpp` (CMake core partagé, copie figée inchangée). Références : [SwitchBrew KIP1](https://switchbrew.org/wiki/KIP1), [hactool kip.c](https://github.com/SciresM/hactool/blob/master/kip.c). Sélection BLZ par les flags du segment, maintien du remplissage zéro des sections non compressées, vérification des lectures et de la taille décompressée déclarée. Témoin local des deux fonctions C++ exactes avec VFS en mémoire et données synthétiques non sensibles : GCC/Clang O0/O2 UBSan, ancien 4/4 échecs sur un segment non compressé avec remplissage, nouveau 4/4 réussites (dont BLZ valide et lecture incomplète). Empreintes FNV-1a constructeur `a8c3df89` → `e681bcbb`, BLZ `e0c95719` → `d4565343`. Le profil KProcess et ses permissions restent inchangés : qualification KIP autonome NS1/NS2 et gestion des budgets d'allocation non acquises. Aucun build PS5 ni démarrage KIP intégré démontré.


### 3 décembre 2026 — cohérence du catalogue NX et du NPDM interne

Vendor `7b1a79d9bbf0dfb5a598c3858cbc97ab9461afd8`, propriétaire `encore-active/eden/src/core/loader/nx.cpp`. [NxFormat SPEC](https://github.com/fab918/nxformat/blob/5945353a297884108240dd496ad00462961942a4/docs/SPEC.md) définit NxApplication.platform (1 NS1, 2 NS2) à partir des métadonnées validées ; [Lichii #1456](https://git.nite07.com/nite/Lichii/commit/e1320f64d78e33872fa95cd28f54afca606b0e3b) utilise cette plateforme avant le noyau. OpenTree vérifie désormais également la concordance avec ProgramMetadata::IsSwitch2 avant la publication du loader extrait. Témoin local de la fonction exacte (FNV-1a `518ebe76` → `7ad8a6ee`, catalogue et VFS simulés) : ancien 4/4 échecs, nouveau 4/4 réussites avec GCC/Clang O0/O2 UBSan. Cas NS1/NS2 concordants, deux divergences, NPDM absent/invalide, mauvais Title ID et NSO invalide/tronqué. Le chemin NX NCA et les mises à jour externes restent à qualifier. Aucune exécution intégrée ni validation console démontrée.


### 3 décembre 2026 — XCI / NCA : partitions et ressources facultatives

Vendor `0d27aee7209603f64dcb3da73dea727682998013` : propriétaires communs `encore-active/eden/src/core/loader/xci.cpp` et `nca.cpp`, listés dans core/CMakeLists.txt, précédemment identiques à Eden figé. Même famille d'omissions dans Lichii `562f4cd57b5b6deec2e45e1e7c3e37db837cc7e1`. Les fonctions XCI VerifyIntegrity, ReadUpdateRaw, ReadProgramIds et ReadManualRomFS respectent désormais les statuts du conteneur et de la partition avant leur utilisation. Les fonctions NCA ReadBanner et ReadLogo gèrent les ressources de présentation absentes. Le manifeste des overrides déclare les deux TU. Témoin C++ local des six corps exacts (FNV-1a d9e6654a, 98fdadf9, b954bbec, fb2f32d3, c5fb0a61, 6730c788), objets VFS/conteneurs simulés : GCC et Clang O0/O2 UBSan, 4/4 configurations réussies ; -Werror avec exception préexistante unused-parameter. Cas de ressources disponibles, absentes, statuts d'ouverture non réussis, vérification annulée. Pas de test ancien provoquant un crash ni de preuve de démarrage intégré. Politique de sélection des mises à jour et génération inchangée.


### 3 décembre 2026 — NPDM effectif avant initialisation mémoire NCA

Candidat vendor `d9e45f8f7e3a80a3d264fad8df5f7d43654bfe3b`. Le frontend natif `headless/main.cpp` crée les factories et enregistre FrontendManual avant System::Load. Le propriétaire `core.cpp` du profil PS5 dual-NPDM interroge désormais le même PatchManager::PatchExeFS que le loader NCA (sans déclencher de dump). Le profil est choisi à partir du NPDM effectif si sa lecture est valide ; les chemins ExeFS extrait, NSP extrait, NRO, NUP et NX ne sont pas modifiés. Témoin local de la fonction exacte (FNV-1a 318ffabc → 3ee44e4c, objets VFS/ProgramMetadata et résolution simulés), GCC/Clang O0/O2 UBSan : 4/4 anciens échecs et 4/4 nouveaux succès. Témoin existant étendu. Les comparaisons historiques conservent leurs prédécesseurs exacts. La résolution du cas NCA sans ExeFS initial, les snapshots NX NCA, la vérification IPC et les métadonnées KIP restent ouvertes. Le vrai PatchExeFS est appelé deux fois pour les chemins NCA à NPDM valide ; coût de résolution non mesuré, pas de second dump. Ni compilation PS5, ni preuve d'une édition NS2 mise à jour sur console.


### 3 décembre 2026 — NCA sans ExeFS initial

Vendor `908e645ca7b2cc36f24d28798d4243939faef78c` : le résolveur partagé AppLoader_NCA::ResolveProgramExeFS reprend le fallback existant du loader vers le contenu Program de mise à jour installé. Le sélecteur pré-kernel utilise ce même résolveur avant PatchExeFS ; les autres routes restent inchangées. Le corps exact du résolveur (FNV-1a e5fb2edb) a passé GCC/Clang O0/O2 sous UBSan avec VFS/provider simulés : priorité au programme de base, fallback présent/absent, répertoire absent, refus d'un programme invalide ou non-Program. Le témoin pré-kernel existant est étendu aux quatre routes NCA, NSP, XCI et NAX ; son exécution CI reste nécessaire. Pas de modification de la politique des mises à jour, pas de test console. Les snapshots NX natifs restent distincts.


### 3 décembre 2026 — géométrie de l'image KIP

Vendor `908e645ca7b2cc36f24d28798d4243939faef78c`, propriétaire `encore-active/eden/src/core/loader/kip.cpp`, sélectionné par core/CMakeLists.txt et enregistré dans le manifeste des overrides. [hactool kip.c](https://github.com/SciresM/hactool/blob/master/kip.c) aligne la fin de la BSS et la distingue de la fin des données initialisées. Le CodeSet est construit à partir des étendues des sections réellement chargées ; les pages de données comprennent la BSS et son éventuel espace de remplissage. Le cas sans BSS ne tronque plus l'image. Le helper exact PageAlignSize/BuildKipCodeSet (FNV-1a f6e7cabf) a été compilé et exécuté localement sur cinq géométries synthétiques valides : GCC/Clang O0/O2 UBSan, 4/4 configurations réussies. Les métadonnées et permissions KProcess restent inchangées ; aucune qualification de sysmodule invité ni compilation PS5.


### 3 décembre 2026 — priorité des snapshots NX

Candidat vendor `9ae1b477c8d75f20311e249ee671e39742819bc6`, propriétaire `encore-active/eden/src/core/loader/nx.cpp`, Impl::Latest. [NxFormat SPEC](https://github.com/fab918/nxformat/blob/5945353a297884108240dd496ad00462961942a4/docs/SPEC.md) distingue les types base, update, standalone update, DLC et unknown. Politique Encore retenue : un type inconnu ne supplante plus une base ou une mise à jour connue et activée ; le fallback historique des archives uniquement inconnues est préservé. Témoin local du corps Latest avec catalogue et paramètres simulés : GCC/Clang O0/O2 sous UBSan, ancien échec 4/4 sur base valide + type inconnu plus récent, nouveau succès 4/4 sur 11 cas (ordre, égalité, DLC, programme distinct, mises à jour désactivées et fallback inconnu). Pas de validation intégrée ni console. Les identités multiprogrammes et les snapshots natifs restent ouverts.


### 3 décembre 2026 — cohérence du Program ID NX natif

Candidat vendor `9024221f682012f8fd5d22e9092a92ae0b99bddd`. `AppLoader_NX::Impl::OpenNative` vérifie le Program ID retourné par AppLoader_NSP avant de publier le loader et les ressources. La sélection interne NSP peut sinon retomber sur un autre programme. Le Program ID retenu correspond au programme effectivement demandé ; le filtre du provider utilise son identifiant de base via le helper commun existant. Les additions d'index sont vérifiées dans Open et OpenNative. Témoin local du corps OpenNative exact (FNV-1a 7b11587c → 7be21b4a), dépendances simulées, huit scénarios par configuration GCC/Clang O0/O2 sous UBSan : ancien 8/32, nouveau 32/32. Le garde dans Open et le filtre provider sont contrôlés par lecture source uniquement ; validation intégrée NX multiprogramme nécessaire. Pas de preuve de démarrage invité ni de compilation PS5.


### 3 décembre 2026 — origine de la section de code KIP

Candidat vendor `039ad9c16d2b76cb90f6ca51758afc6a41529dbd`. `BuildKipCodeSet` refuse désormais un offset texte non nul, conformément à l'invariant `start_address == 0` de [Atmosphère, MakeCreateProcessParameter](https://github.com/Atmosphere-NX/Atmosphere/blob/6b0c077b4c608a3a2ee712b8dc35fee87ceb62e8/libraries/libmesosphere/source/kern_k_initial_process_reader.cpp). Témoin local des helpers exacts FNV-1a 63e41aef → 9d9e0261, objets KIP/CodeSet simulés : GCC et Clang O0/O2 UBSan -Werror, ancien 28/32, nouveau 32/32. Huit scénarios par configuration, incluant BSS, section vide, chevauchement et origine texte. Pas de modification des métadonnées ni des permissions KProcess ; pas de validation intégrée ou PS5.


### 3 décembre 2026 — cohérence des flags d'architecture KIP

Candidat vendor `5019481c9c840002360e470a48b260c27da89c64`. Le constructeur KIP refuse désormais la combinaison exécutable 32 bits / espace d'adressage 64 bits, conformément à [Atmosphère, MakeCreateProcessParameter](https://github.com/Atmosphere-NX/Atmosphere/blob/6b0c077b4c608a3a2ee712b8dc35fee87ceb62e8/libraries/libmesosphere/source/kern_k_initial_process_reader.cpp#L190). Témoin local du constructeur exact FNV-1a 2484c80b → 9447f77b, VFS simulé, en-têtes KIP de 256 octets et sections non compressées : GCC/Clang O0/O2 UBSan -Werror, ancien 24/32, nouveau 32/32 (huit combinaisons par configuration, flags 0x10 et 0x30 désormais rejetés). Aucune modification du chemin KProcess, des capacités ou permissions ; validation intégrée et PS5 non effectuée.


### 3 décembre 2026 — suppression du tampon BSS KIP redondant

Candidat vendor `8d0ba76b3ab56ee092c68d1595ee23faab623607`. Le constructeur KIP ne matérialise plus le BSS sans payload ; BuildKipCodeSet assure le zéro-fill final. Le getter conserve le contenu observable pour les KIP valides ; les sections ayant un payload restent inchangées. Référence [Atmosphère, GetBinarySize et GetSize](https://github.com/Atmosphere-NX/Atmosphere/blob/6b0c077b4c608a3a2ee712b8dc35fee87ceb62e8/libraries/libmesosphere/include/mesosphere/kern_k_initial_process_reader.hpp#L101). Témoin local exact constructeur/getter FNV-1a 9447f77b → ef109f26 et 2c7f67dc → fdda84e2, VFS simulé, GCC/Clang O0/O2 UBSan -Werror : ancien 16/28, nouveau 28/28 ; les échecs anciens portent sur la rétention inutile, pas le contenu. BSS synthétiques jusqu'à 8 Mio, zéro-fill et contenu vérifiés, pas de mesure RSS ni PS5. Validation intégrée restante.


### 3 décembre 2026 — parcours des entrées INI1

Candidat vendor `c1c1c8387177cd3d1811ee79e75ad0b90fa73903`. Le parseur INI1 relisait systématiquement le premier KIP, faute d'avancement de l'offset. Le candidat calcule l'étendue stockée de chaque entrée selon le parseur KIP existant, respecte la taille déclarée du conteneur et ne publie les entrées qu'après succès de l'ensemble. Référence : [Atmosphère, parcours KIP](https://github.com/Atmosphere-NX/Atmosphere/blob/6b0c077b4c608a3a2ee712b8dc35fee87ceb62e8/libraries/libmesosphere/source/kern_initial_process.cpp#L69). Témoin local exact du constructeur INI FNV-1a 67d5f436 → f6a9c228, helper cb5aebdc, constructeur KIP courant, VFS simulé, KIP synthétiques non compressés : GCC/Clang O0/O2 UBSan -Werror, ancien 16/36, nouveau 36/36. Le calcul conserve les six descripteurs du parseur existant ; pas de changement du format de sections ni validation complète des processus invités. Le candidat de suppression de l'heuristique Pointer Buffer reste exclu, en attente de qualification de compatibilité.


### 3 décembre 2026 — géométrie CPU du chargement KIP

Candidat vendor `c50e4b9cad4a835cde9844cf8af2fa47cc92fdb7`. Le chemin application existant transmet désormais les deux flags indépendants de largeur CPU et d'espace d'adressage au lieu de toujours utiliser le défaut 64/39 bits. Référence [Atmosphère, paramètres du processus initial](https://github.com/Atmosphere-NX/Atmosphere/blob/6b0c077b4c608a3a2ee712b8dc35fee87ceb62e8/libraries/libmesosphere/source/kern_k_initial_process_reader.cpp#L215). Identité, permissions, capacités, priorité/core et quotas par défaut conservés ; priorité et pile de lancement retournées par le chargeur inchangées. Témoin local du corps exact AppLoader_KIP::Load FNV-1a 2f0b87c5 → b1d6110e, KProcess, métadonnées et géométrie simulés, GCC/Clang O0/O2 UBSan -Werror : ancien 32/40, nouveau 40/40. Pas de preuve d'initialisation réelle des tables de pages/JIT ni des processus initiaux. Candidat Pointer Buffer non inclus. Publication subordonnée à la qualification d'intégration et à la coordination CI.

Qualification locale complémentaire : corps exacts extraits et vérifiés par FNV-1a AppLoader_KIP::Load (main 1117884d, candidat d3ac0b70), ProgramMetadata::GetDefault/LoadManual/accesseurs f38a5341, KProcess::LoadFromMetadata 824dcf15 ; GCC/Clang O0/O2 UBSan -Werror, main 34/42 et candidat 42/42 par configuration. Couverture des flags CPU/adresse, adresse de code, politique par défaut, paramètres de lancement, erreurs d'initialisation/allocation et absence de chargement après échec. Les champs metadata, KIP synthétique, CodeSet, Initialize, allocateurs et interfaces restent simulés ; pas de preuve de tables de pages réelles, de JIT exécuté ni de console. La publication vendor peut précéder le pin moteur pendant les CI existantes, qui conservent leur gitlink immuable.

Qualification élargie : reproduction locale du témoin précédent 34/42 → 42/42 dans chacune des quatre configurations, puis ajout des corps exacts KIP::KIP (FNV-1a 027e7408, 2186 octets) et PageAlignSize/BuildKipCodeSet (918bb404, 1815 octets), vérifiés contre les blobs GitHub du vendor c50e4b9c. VFS en mémoire et structures hôtes simulées, fixtures KIP binaires non compressées ; GCC/Clang O0/O2 UBSan -Werror, ancien 40/48 et nouveau 48/48 par configuration. Vérification du contenu des segments, de leur taille/position, du zéro BSS, de la propagation des paramètres CPU/VA, de six cas de rejet (magic, origine texte, BSS chevauchante, RO chevauchante, payload tronqué, en-tête tronqué). Accesseurs, décompression non exercée, KProcess::Initialize, pages/JIT et chargement final simulés ; aucune validation console. Pas de nouveau test CI, ni nouveau changement runtime.

### 4 décembre 2026 — délégation des métadonnées NAX

Vendor `7ebaf31e6ab7c5f41ea7fadfd472d38ef882dcaa` : `encore-active/eden/src/core/loader/nax.cpp` et son header délèguent ReadTitle et ReadControlData au chargeur NCA existant après contrôle du statut NAX. Le propriétaire est déclaré dans le manifeste active-tu-overrides et dans core/CMakeLists.txt. Omission également constatée dans Lichii `562f4cd57b5b6deec2e45e1e7c3e37db837cc7e1`. Témoin local C++ des deux nouveaux corps et des deux corps NCA (NACP, statut NAX et interfaces simulés) : GCC/Clang O0/O2 UBSan -Werror, 6/6 assertions par configuration ; ancien échec dès la première assertion. Métadonnées absentes, présentes et erreur NAX avec sorties conservées. Pas de modification des algorithmes cryptographiques, de la sélection du programme ou du démarrage. Qualification du conteneur NAX complet et console toujours non acquise ; les métadonnées ne deviennent disponibles que lorsque le loader NCA les possède.

### 4 décembre 2026 — PFS0 / HFS0 : cohérence des membres du conteneur

Vendor `68e39de8099848346c1571f50b84de1bd8f72ced`, propriétaire `encore-active/eden/src/core/file_sys/partition_filesystem.cpp`, sélectionné par le bloc VFS natif de CMake et déclaré dans active-tu-overrides. Le constructeur refuse une entrée dont les données ne tiennent pas dans le conteneur et ne publie aucun membre partiel en cas d'erreur ; le fichier nul est également rejeté. Même omission dans Lichii (blob `29843121f97a1a88afb671cbd914d8f9ecfbee44`), comparaison avec hactool pfs0.c/hfs0.c. Témoin local du constructeur reproduit avec VFS en mémoire : GCC/Clang O0/O2 UBSan -Werror, conteneurs PFS0 et HFS0 complets acceptés, conteneurs ordinaires tronqués précédemment acceptés et maintenant refusés, état partiel vidé ; entrée nulle refusée dans le candidat. Structures et VFS simulés, aucun test intégré ni PS5 réalisé. Aucun changement de politique cryptographique ou de sélection du programme.

### 4 décembre 2026 — NACP : décodage commun des métadonnées NS1/NS2

Vendor `dd37cf43715d6b037baed8ebf3eb3ef9ef7ea60f`, propriétaire `encore-active/eden/src/core/file_sys/control_metadata.cpp`, listé dans core/CMakeLists.txt et déclaré dans active-tu-overrides. Backport ciblé du lecteur Lichii (blob `324ba60df28fba1cc398528726d860eb409cc55a`) : borne du champ de longueur, fin réelle du flux raw-deflate et copie de LanguageEntry entières uniquement. Ajout du contrôle de lecture complète et de l'entrée nulle. Ce correctif protège aussi le lecteur de métadonnées ExeFS appelé par NUP indépendamment du choix de la vue effective. Témoin local des deux fonctions candidates, structures NACP et VFS simulées, zlib hôte réelle : 10 scénarios par configuration GCC/Clang O0/O2 UBSan -Werror, tous réussis (plain, flux valides 1/18/32 entrées, rejets de données incomplètes ou invalides). Pas de compilation intégrée ni validation console. La sélection des NACP NUP et les métadonnées brutes valides ne sont pas modifiées ; la concordance des contrôles d'admission NUP reste à vérifier.

### 4 décembre 2026 — NUP : métadonnées du programme effectivement sélectionné

Le propriétaire moteur `headless/nup_v1_native_loader.cpp`, compilé par `headless/nup_v1_runtime.cmake`, valide aussi le NACP du répertoire associé au main sélectionné (nom canonique puis extension .nacp comme le délégué ExeFS). La priorité TLV / control.nacp de la vue effective est préservée ; le contrôle du programme sélectionné devient le repli en l'absence des précédents. Les deux délégués reçoivent la même sélection ExeFS. Deux cas positifs ajoutés au témoin NUP existant (sidecar alternatif et program1 embarqué) ; compilation et exécution CI en attente, aucun résultat console. Pas de changement vendor ni nouvelle voie de chargement.

Qualification des deux correctifs précédents (PFS0/HFS0 et NACP commun) : les chiffres des témoins locaux rapportés dans les entrées précédentes ne sont pas accompagnés ici de sorties d'exécution vérifiables. Les considérer comme non confirmés indépendamment jusqu'à reproduction ou preuve CI du scénario correspondant.

### 4 décembre 2026 — qualification des formats : propriétaire PFS0 actif

Reproduction locale observée sur vendor `dd37cf43715d6b037baed8ebf3eb3ef9ef7ea60f` : fonctions PFS0/HFS0 et NACP transcrites depuis les blobs `63186bcbaf100ed58e20d66bf7be3cf0f48a63d6` et `61f27f6922a0c2421fafbea35f988aa65836520d`, VFS et ABI simplifiés, zlib réelle, GCC/Clang O0/O2 UBSan -Werror : 7/7 cas PFS0/HFS0 et 6/6 cas NACP par configuration (52/52 cumulés). Ce résultat ne confirme pas rétroactivement les autres témoins chiffrés précédents. Préflight NUP 47243689487 vert, étape du chargeur avec ABI hôte réussie ; 4/4 CI vendor vertes. Le témoin NSP existant `tools/ns2/test_real_extracted_nsp.py` est réorienté vers `vendor/encore-active/eden/src/core` et vérifie aussi le refus d'une archive incomplète sans publication partielle. Ce script modifié reste à exécuter ; pas de nouveau workflow ni build PS5, aucun nouveau changement runtime.


### 4 décembre 2026 — TestBench : sondage NCA inutile pour NSO/NUP

Run [47254043969](https://github.com/niakw/Encore-TestBench/actions/runs/47254043969), moteur `456076af`, vendor `dd37cf43` : ExeFS ZBIC validé, quatre variantes sur six vertes. NSO autonome et NUP atteignent OutputDebugString et arrêt propre, mais deux et une assertions AES respectivement restent bloquantes. Le NUP confirme en plus son identité de package/NPDM. Le candidat vendor `16feb003d7ef928882d06794f3f9612119bc2423` reconnaît NSO avant NCA, sans modifier la priorité ExeFS ni les autres parsers ; le frontend moteur évite le fournisseur manuel NCA lorsque le sondage existant reconnaît NUP ou NSO. La validation réelle du contenu reste celle du chargeur. Aucune modification AES, clé, signature ou politique d'admission. Référence historique Yuzu 0-1734 (Debian). Contrats de routage étendus dans le témoin ExeFS existant ; hypothèse causale à vérifier sur le prochain ELF Linux, aucune validation console.
