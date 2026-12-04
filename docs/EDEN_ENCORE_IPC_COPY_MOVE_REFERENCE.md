# Eden Encore — Référence IPC COPY / MOVE

**État : qualification progressive, 4 décembre 2026.** Ce document distingue les résultats expérimentaux, les choix provisoires et les preuves encore manquantes. Il ne constitue pas une validation du firmware Nintendo ou de la PS5.

## 1. Révisions et reproductibilité

| Composant | Révision |
|---|---|
| Moteur des essais ciblés | `94b1949bfd5ff6bff3b2c7f1eea8f0fe39a97b2c` |
| Vendor des essais ciblés | `a8d76a6404a02b28510d316c9330594187417b7d` |
| TestBench des essais ciblés | `475642230e11aa91f27ec77e98cb47fb56d37f83` |
| libounce des essais | `00c83479fa023404d71736eaa9afe95fbfc303e8` |
| Moteur HEAD revérifié | `55ffe8a90c21046ea7ffed5dc31c2f7d73261563` |
| TestBench HEAD revérifié | `5e8b7bc9fb3b12ba595baaf331971f1f96d47311` |

Le gitlink vendor du moteur revérifié correspond à la révision vendor ci-dessus. Les résultats d'un essai épinglé ne sont pas automatiquement attribués à un nouveau moteur.

Sources : [premier workflow](https://github.com/niakw/Encore-TestBench/actions/runs/47392506788), [second workflow](https://github.com/niakw/Encore-TestBench/actions/runs/47393635381), [code libounce épinglé](https://github.com/ouncebrew/libounce/blob/00c83479fa023404d71736eaa9afe95fbfc303e8/nx/source/switch2/services/gsv.c), [rapport intégré](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47393635364-1.md).

## 2. Objectif et règle de décision

Optimiser le système complet et non une fonction isolée : client invité → format IPC → service HLE → publication kernel → table de handles → attente/signal → soumission GPU → présentation → fermeture. Ne jamais substituer MOVE à COPY uniquement parce que libounce utilise MOVE ailleurs. Ne jamais supposer que le comportement d'un émulateur prouve celui du firmware. Aucun choix par Title ID, aucun double descripteur ajouté pour masquer un désaccord, aucun changement de durée de vie sans preuve.

COPY crée une référence cliente sans consommer la référence du fournisseur. MOVE transfère une référence appartenant à la réponse ; un événement persistant exige une référence de transfert indépendante. Une session nouvellement créée peut transférer sa référence créatrice, sous réserve que la session serveur et le gestionnaire soient maintenus correctement. Un objet de domaine n'est pas un handle kernel.

## 3. Résultats effectivement exécutés

### Parseur TIPC libounce, 4/4 GCC/Clang, O0/O2, UBSan

| Réponse | Attente du lecteur | Observation |
|---|---|---|
| COPY | COPY | 0x1234 |
| MOVE | MOVE | 0x5678 |
| COPY | MOVE | 0 malgré succès IPC |
| MOVE | COPY | 0x5678 dans le scénario à un handle |
| COPY + MOVE | COPY | 0x1234 |
| COPY + MOVE | MOVE | 0x5678 |
| Erreur IPC | MOVE | Valeur sentinelle 0xdead inchangée |

Asymétrie confirmée pour `tipcParseResponse`, avec décodage HIPC sous-jacent. Les paquets sont synthétiques. Le résultat MOVE→COPY n'est pas une garantie d'ABI, de lecture multi-handle, de conformité CMIF ou de durée de vie kernel.

### Méthodes C++ de production, 24/24 (objets kernel simulés)

| Groupe | Résultat | Couverture |
|---|---|---|
| VI2 11/31/32, IPC | 4/4 | Sélection des descripteurs et réponses |
| VI2 VSync/OOM | 4/4 | Duplication, événements persistants, rollback, timer |
| Syncpoint 22 | 4/4 | Référence conservée, ouverture, répétition, rollback |
| GPU 12 | 4/4 | Même slot, slots distincts, échec allocation/ouverture/queue |
| GPU 22 v2 | 4/4 | Référence de session préexistante et transferts répétés |
| GPU 22 v4 | 4/4 | Sessions distinctes, échec création, rollback, libération |

Total 28/28 contrôles distincts au sens des configurations et familles ci-dessus ; cela ne signifie pas 28 jeux ou 28 tests kernel intégrés. Les deux workflows IPC sont verts. Les témoins utilisent les méthodes originales extraites mais pas les véritables objets kernel.

## 4. Matrice de décision par fonction

| Service/commande | Client libounce / preuve | Encore actuel | Décision provisoire | Niveau de preuve |
|---|---|---|---|---|
| VI2 11 Event | MOVE pour requête de négociation libounce | MOVE sur requête négociée, COPY autrement | Conserver distinction de protocole | Hôte C++ + parseur |
| VI2 31 VsyncEvent | MOVE | MOVE si dialecte négocié, COPY sinon | Conserver ; vérifier ordre 11→31 et vie de session | Hôte C++ |
| VI2 32 VsyncEvent | COPY dans contrat de duplication Encore | COPY | Conserver, vérifier identité du handle entrant et du même événement | Hôte C++ ; ABI Nintendo non prouvée |
| Syncpt 22 GetSlotEvent | `gsvSyncCreateEvent`: MOVE | MOVE avec Open indépendant | Conserver provisoirement | Hôte C++ + déclaration libounce |
| GPU 12 GetNotificationEvent | `gsvGpuCreateSlotEvent`: MOVE | MOVE avec Open indépendant | Conserver provisoirement | Hôte C++ + déclaration libounce |
| GPU 22 AcquireWorker v2 | libounce gsvGpuOpenWorker utilise MOVE ; preuve v2 indépendante manquante | MOVE sur session existante | Conserver provisoirement | Hôte C++ |
| GPU 22 AcquireWorker v4 | `gsvGpuOpenWorker`: MOVE | MOVE sur nouvelle session | Conserver provisoirement | Hôte C++ + déclaration libounce |
| GSV 202 OpenSyncptSession | `_gsvSyncCreate`: MOVE | MOVE | Candidat MOVE ; vérifier ouverture/fermeture bout en bout | Source seulement |
| GSV 305 OpenDisplaySession | `gsvOpenVi2`: MOVE | MOVE | Candidat MOVE | Source seulement |
| GSV 497 OpenGpuSession | `gsvOpenGpu`: MOVE | MOVE | Candidat MOVE | Source seulement |
| GSV 906 OpenVideoDecoderSession | `gsvOpenVideoDecoderCreator`: MOVE | MOVE | Candidat MOVE | Source seulement |
| GSV 1402 OpenNvsrvSession | `gsvOpenNvServices`: MOVE | MOVE | Candidat MOVE | Source seulement |
| GSV session enfant décodeur | À vérifier sur client épinglé | MOVE | Non arbitré définitivement | Source Encore seulement |
| Autres sorties GSV (camera, chat, GPU time, attach) | À vérifier individuellement | MIXTE | Ne pas généraliser | Inventaire partiel |

Lichii et EglantinePS5 présentent un `ReturnRawSession` qui renvoie un descripteur COPY dans `nx2_gsv.h`. Cette comparaison statique a été confirmée sur EglantinePS5 `75a552ff945521eb31adf34f34ccb73a003809dc` et Lichii (branche nx2) `a679c03b38adf58d0537061472533f0ad4ba16c2` : `ReturnRawSession` et `GetSlotEvent` émettent COPY dans les deux dépôts. Leur succès console ne prouve pas l'ABI des jeux. Voir [EglantinePS5](https://github.com/heydemoura/EglantinePS5/blob/75a552ff945521eb31adf34f34ccb73a003809dc/Eglantine/src/core/hle/service/nx2_gsv.h) et [Lichii](https://github.com/zortos293/Lichii/blob/a679c03b38adf58d0537061472533f0ad4ba16c2/src/core/hle/service/nx2_gsv.h). L'hypothèse SDK commercial différent reste à démontrer. Une implémentation COPY doit disposer d'un propriétaire de la référence créatrice ; changer uniquement le descripteur ne suffit pas.

## 5. Transport IPC réellement sélectionné

Ne pas analyser le seul `sources/eden/src/core/hle/service/hle_ipc.cpp` : `encore-active/eden/native-hle-overrides.cmake` sélectionne l'overlay `encore-active/eden/src/core/hle/service/hle_ipc.cpp` pour le graphe natif.

Dans `HLERequestContext::WriteToOutgoingCommandBuffer` actif : réservation préalable des handles COPY et MOVE ; annulation des réservations si échec ; tentative de publication TLS ; enregistrement des handles après écriture ; fermeture des références MOVE de réponse à la sortie ; nettoyage des listes ; traitement séparé des IDs de domaine. `KHandleTable::Register` ouvre la référence installée dans la table.

Ces opérations rendent les choix locaux interdépendants : l'objet de service reste vivant pour COPY, MOVE exige une référence possédée par la réponse, et chaque publication doit tenir compte d'un échec de transport. Ces observations de source sont désormais complétées par la qualification transversale de la section 9, sans prétendre exécuter le kernel complet.

Sources : [transport actif](https://github.com/niakw/Prospero.Eden-Encore-vendor/blob/a8d76a6404a02b28510d316c9330594187417b7d/encore-active/eden/src/core/hle/service/hle_ipc.cpp), [table de handles](https://github.com/niakw/Prospero.Eden-Encore-vendor/blob/a8d76a6404a02b28510d316c9330594187417b7d/encore-active/eden/src/core/hle/kernel/k_handle_table.cpp), [sélecteur natif](https://github.com/niakw/Prospero.Eden-Encore-vendor/blob/a8d76a6404a02b28510d316c9330594187417b7d/encore-active/eden/native-hle-overrides.cmake).

## 6. Compatibilité globale : preuves et blocages

Le rapport intégré 47393635364 confirme le lien du vrai binaire Linux, l'exécution NRO IPC SM/FS et une capture Vulkan 2048 NS1. NCES NS2 reste en timeout 30 s. Dernière réponse IPC observée : nx2:nvsrv commande 1 résultat et transport 0 ; dernier compteur syncpoint id 1 guest=514, retired=514. Cela ne démontre ni première frame NS2 ni cause COPY/MOVE. L'audit ciblé n'est pas une qualification exhaustive.

Deux témoins moteur historiques sont obsolètes : `tools/ns2/check_native_gpu_session_ipc_oom_host.py` et `tools/ns2/check_native_gpu_acquire_worker_oom_host.py` exigent encore COPY, alors que le vendor actuel émet MOVE. Ils sont référencés dans `qualify_host_batch.py`. Ne pas considérer leur ancienne couverture comme une preuve du HEAD actuel.

## 7. Critères d'arbitrage et qualification restante

| Chaîne | Invariant à vérifier | État |
|---|---|---|
| GSV 202 → Syncpoint 22 → arm → attente → fermeture | Événement exploitable et stable, propriétaire conservé | Partiel : méthodes isolées |
| GSV 497 → GPU 12 → 21 → 22 → worker | Signal réel, worker vivant, fermeture indépendante | Partiel : méthodes isolées |
| GSV 305 → VI2 11 → 31 → 32 → present | Dialecte correct, même événement, signal après ordre GPU | Partiel |
| GSV 906 → enfant décodeur → Syncpoint/événement | Sessions, buffers, références et fin de flux cohérents | Non testé intégré |
| GSV 1402 → NVDRV → GPU | Ouverture, fermeture, propriété session, événements | Non testé intégré |
| Publication IPC + table de handles | COPY/MOVE mixtes, rollback, durée de vie après fermeture, absence d'IDs de domaine confondus | Qualification transversale partielle réussie (section 9) ; kernel complet à faire |
| NS1 commercial (FC27) | Pas de régression HUD, textures, pacing, événements | Console non qualifiée |
| NS2 homebrew NCES et commerciaux MKW/DKB | Démarrage, soumission, première frame réelle, stabilité | NCES timeout ; console non qualifiée |

Une décision définitive exige le contrat observé du client, une preuve de transport et de durée de vie, un parcours inter-services réel et une validation représentative. Si les deux dialectes sont nécessaires, sélectionner uniquement sur un discriminant de protocole prouvé ; ne pas inventer une heuristique par jeu. La validation console doit comparer le même couple SHAs, même scène et mêmes réglages.

## 8. Bilan

- A — Aucun correctif runtime supplémentaire justifié à ce stade ; conserver les choix existants pendant la qualification.
- B — 40/40 contrôles hôtes cumulés (28 précédents + 12 transversaux, sans compter les répétitions) ; runtime Linux/IPC général/2048 validés dans l'audit cité.
- C — Transport GSV intégré, comparaison des clients commerciaux, sessions enfants, NCES et console restent ouverts.
- D — Document de référence demandé ; ne pas transformer une qualification isolée en certification globale.

**Conclusion : le bon choix n'est pas COPY ou MOVE partout, mais le contrat exact par fonction avec une propriété cohérente de bout en bout.**


## 9. Qualification inter-composants — résultats supplémentaires réels

TestBench commit [`807317c0cf56a11243c52fffb912c3934bb2a10b`](https://github.com/niakw/Encore-TestBench/commit/807317c0cf56a11243c52fffb912c3934bb2a10b), workflow [47395469817](https://github.com/niakw/Encore-TestBench/actions/runs/47395469817), job `ipc-chain` 145259723989. Les quatre jobs du workflow sont terminés avec succès. Les 12 nouveaux contrôles, lus dans les journaux, sont verts sous GCC et Clang, O0/O2, UBSan. Le vendor et libounce restent épinglés aux révisions indiquées en section 1.

| Famille | GCC O0 | GCC O2 | Clang O0 | Clang O2 |
|---|---|---|---|---|
| `SERVICE_WRITER_READER_PASS` | PASS | PASS | PASS | PASS |
| `MIXED_COPY_MOVE_PASS` | PASS | PASS | PASS | PASS |
| `TRANSPORT_ROLLBACK_PASS` | PASS | PASS | PASS | PASS |

Le test réutilise les véritables méthodes Syncpoint 22, GPU 12 et GPU 22, le véritable `HLERequestContext::WriteToOutgoingCommandBuffer` actif et `tipcParseResponse` de libounce. Il alterne les services dans une même table de handles simulée, vérifie le handle lu par libounce, les références persistantes, la fermeture indépendante d'événement et de worker, le mélange COPY/MOVE, l'échec de réservation, l'échec d'écriture TLS et la reprise.

Limite : les fabriques de sessions, la table de handles, la mémoire TLS et la construction du header de réponse sont des témoins. Le test ne démontre ni l'ordonnancement complet du kernel, ni l'ABI commerciale, ni le signal d'un vrai GPU, ni l'ouverture/fermeture de tous les enfants GSV. Les contrôles de domaine ne sont pas exécutés par cette matrice. La prochaine qualification doit passer par un véritable NRO invité qui enchaîne les appels GSV/Syncpoint/GPU/VI2 dans le runtime Linux, puis une validation PS5 représentative.

Aucun changement runtime moteur/vendor, aucun build PS5. Le commit TestBench a déclenché automatiquement un audit consolidé [47395469903](https://github.com/niakw/Encore-TestBench/actions/runs/47395469903), désormais terminé : audit graphique en échec sur le timeout NCES, sans régression de la fixture IPC ni de la capture NS1. Aucun run annulé par ce chantier. Ce document est livré comme fichier local et non publié dans le dépôt moteur afin de ne pas provoquer de modification concurrente du moteur.


## 10. Qualification réelle inter-services dans deux exécutions NCES

Analyse des archives d'exécution originales (et non des seuls rapports résumés), le 4 décembre 2026. Aucune nouvelle exécution nécessaire : deux audits intégrés distincts ont déjà exercé la chaîne.

| Audit | Moteur effectivement exécuté | Vendor | Artefact brut |
|---|---|---|---|
| [47393635364](https://github.com/niakw/Encore-TestBench/actions/runs/47393635364) | `94b1949bfd5ff6bff3b2c7f1eea8f0fe39a97b2c` | `a8d76a6404a02b28510d316c9330594187417b7d` | 15871312797 |
| [47395469903](https://github.com/niakw/Encore-TestBench/actions/runs/47395469903) | `8e56a4e9e64f5d02e5361b35234a412993bcb141` | `a8d76a6404a02b28510d316c9330594187417b7d` | 15873056317 |

Les SHA proviennent de `guest/guest-report.json` ; les logs de build contiennent `ENCORE_ACTIVE_EDEN_SOURCE_CLOSURE_PASS` et les compilations `hle_ipc.cpp.o` et `k_handle_table.cpp.o`. Le script `tools/build-headless-host.sh` stage l'arbre canonique `encore-active/eden` avant la configuration Linux. La sélection native conditionnelle dans `native-hle-overrides.cmake` ne signifie donc pas que le runtime Linux utilise forcément la version figée dans `sources/eden`. Les résultats ci-dessous concernent le véritable runtime Linux de ces audits, pas le binaire PS5.

### Réponses IPC observées (résultat 0, transport 0)

| Service et commande | Audit 47393635364 | Audit 47395469903 | Portée de la preuve |
|---|---:|---:|---|
| GSV 202 | 2 | 2 | Session Syncpoint ouverte et utilisée ensuite |
| GSV 305 | 1 | 1 | Session VI2 ouverte et utilisée ensuite |
| GSV 497 | 2 | 2 | Session GPU ouverte et utilisée ensuite |
| GSV 1402 | 2 | 2 | NVDRV délégué utilisé ensuite |
| GPU 12 | 4 | 4 | Notification ; chaîne worker poursuivie |
| GPU 21 | 2 | 2 | Demande worker |
| GPU 22 | 2 | 2 | Worker acquis ; opérations enfants observées |
| Worker 101 / 102 / 211 / 213 | 13 / 2 / 14 / 1 | 13 / 2 / 14 / 1 | Opérations mémoire et mapping réelles du service |
| Syncpoint 21 / 103 | 2 / 42 | 2 / 42 | Allocation de slot et interrogation du compteur |
| VI2 11 / 31 | 1 / 1 | 1 / 1 | Notifications et événement indexé |
| VI2 229 | 1 | 1 | QueueBuffer accepté selon le chemin de succès du C++ actif ; pas une image affichée |
| GSV 906 / Syncpoint 22 / VI2 32 | 0 / 0 / 0 | 0 / 0 / 0 | Non observés dans la fenêtre échantillonnée ; aucune validation intégrée spécifique |

Dans chaque exécution, 256 réponses IPC sont conservées : 255 succès applicatifs et une réponse `ISelfController:2000` à `0x280f3` (transport 0), suivie d'une réouverture réussie. Le propriétaire `service.cpp` limite explicitement cette journalisation aux 256 premières réponses. Il ne faut donc pas interpréter le dernier échantillon comme la dernière transaction réelle, ni multiplier les 512 observations en « tests indépendants ». Les traces ne contiennent ni le header COPY/MOVE effectif ni les valeurs de handles ; la preuve du descripteur est celle du code et des témoins, tandis que les appels enfants démontrent l'utilisation réelle des sessions pour ce workload.

### Frontière graphique restante

Les deux audits observent une cible Syncpoint 512 ; dernière interrogation : guest/retired 514/514 puis 512/512, respectivement. NCES reste en timeout 30 s, malgré l'acceptation de VI2 229. La capture Vulkan 2048 NS1 et la fixture IPC SM/FS restent vertes. Les replay GDB disposent d'une capture de piles ; dans le dernier replay, les six CPUCore sont dans `PhysicalCore::Idle`, le thread GPU dans `SPSCQueue::Pop`, le worker Vulkan dans `Scheduler::WorkerThread`, le thread VSync dans `Common::Event::Wait`, et le thread principal headless dans sa condition d'attente. Il s'agit d'une seconde exécution de diagnostic : ce n'est pas une preuve d'un deadlock dans la première capture.

La commande VI2 263, observée avant 354 et 229, est une inscription de changement de fréquence et non une demande de signal périodique VSync. Le client original [libounce vi2.c à 00c83479](https://github.com/ouncebrew/libounce/blob/00c83479fa023404d71736eaa9afe95fbfc303e8/nx/source/switch2/services/vi2.c) confirme le signal initial et la gestion du slot réutilisable. Ne pas transformer 263 en source 60 Hz pour tenter de corriger un timeout.

### Décision actualisée

- Conserver les choix MOVE de GSV 202/305/497/1402 et GPU 12/22 pour l'instant : leur utilisation inter-services est observée sur deux exécutions Linux réelles. Cela ne démontre ni l'optimalité face à tous les clients, ni l'ABI commerciale.
- Conserver le contrat adaptatif VI2 11/31 ; 32 reste COPY. Ne pas assimiler l'événement de changement de mode créé par 31 à un événement VSync périodique lorsqu'il est associé à 263.
- Syncpoint 22 : les tests de méthode et de transport simulé restent valides ; NCES utilise ici le chemin de lecture du compteur, et n'apporte pas de preuve de la consommation de cet événement.
- GSV 906, enfants décodeur, VI2 32 et cycles de fermeture complets : restent à qualifier. Les deux anciens témoins GPU 12/22 du moteur sont encore obsolètes sur `74723e14226d21cfd36df0127a39a91be6705c2e` ; ne pas assimiler les résultats TestBench à leur correction.
- Pour NCES, la prochaine frontière utile est QueueBuffer accepté → acquisition du buffer → composition → présentation Vulkan → capture. Aucun retour global à COPY n'est justifié par les preuves actuelles. Aucun correctif runtime causal n'a encore été démontré à cette frontière.

État vérifié en fin de passe : moteur `0ca43867ae88ac4a97347486af979ff8dce8bbcc`, vendor `a8d76a6404a02b28510d316c9330594187417b7d`, TestBench `4382aefb35ee984f7cdedeeaa9b4512b7ac8c618`. Gitlink conforme ; CI moteur en cours à la suite d'un changement concurrent de démarrage NS2 et de rollback FS. Aucun commit ni build supplémentaire réalisé par cette passe. Les 40/40 qualifications hôtes précédentes restent distinctes des deux observations intégrées NCES, qui sont en échec graphique.

## 11. Qualification transversale : propriété de la composition et fin de fence

### Résultats réels des archives existantes

Les deux replay GDB des audits 47393635364 et 47395469903 ont été relus depuis les ZIP originaux. Dans les deux captures, les six cœurs invités attendent dans `PhysicalCore::Idle`, le thread GPU dans `SPSCQueue::Pop`, le worker Vulkan dans `Scheduler::WorkerThread`, le thread de retraite des fences dans `ReleaseThreadFunc`, le `VSyncThread` dans `Common::Event::Wait`, et le thread principal dans sa condition d'attente de capture. Ces captures sont des reproductions de timeout, pas les piles de la première exécution. Elles ne démontrent ni un deadlock global ni l'absence de progression entre les instantanés.

Les deux archives confirment également les PASS du témoin `check_native_vi2_present_release_order_host.py` (4 configurations), de `check_native_vi2_output_ipc_host.py` (4 configurations), des témoins F05 de transfert de présentation, et du readback F07 (2048 cas à O0 et O2). Leurs GPU, WSI et/ou objets sont simulés selon le témoin. Aucun de ces PASS ne constitue une preuve de scanout PS5.

Le code public de NCES, [a21c2c92](https://github.com/PennyLoafer5/nces-switch2/blob/a21c2c92d60b7fb15f95fc1c5861fbe3ea8972e3/src/main.cpp), crée un renderer SDL accéléré avec VSync et appelle `SDL_RenderPresent` dans la boucle principale. Le SHA source exact de l'asset publié n'est pas attesté par ce seul dépôt ; comparaison de comportement seulement.

### Écart upstream et propriétaires réels

- Lichii [beaf9c35 / #1640](https://github.com/zortos293/Lichii/commit/beaf9c350d1773d1db727b774e33e89fa5fee6bb) distingue la fence invitée atteinte de la composition réellement terminée ; il ajoute un callback de fin de composition.
- Lichii [969da96c / #1992/#1996](https://github.com/zortos293/Lichii/commit/969da96cf81e45b03f8c36f53a86894212663dd8) transfère la composition au propriétaire du scheduler lorsque le dernier syncpoint est atteint sur un thread de service/CDMA, sans attendre ce propriétaire depuis le thread de notification.
- Encore `GPU::Impl::RequestComposite` enregistre des actions Host1x. La dernière action appelle directement `renderer->Composite(composite_layers)`. Le propriétaire `SyncpointManager::Increment` appelle les actions sur le thread qui incrémente, hors du verrou. Le service de décodage vidéo et CDMA possèdent effectivement des sites `IncrementGuest`. Ces sources constituent un chemin possible de composition hors propriétaire ; aucun appel hors propriétaire dans un jeu particulier n'a encore été mesuré.
- `WaitForComposite` attend le numéro de requête CPU `RequestSyncOperation`, qui peut être terminé lorsque les callbacks de fence sont seulement enregistrés. Le témoin existant `tools/check-native-gpu-composite-syncpoint-host.py` signale déjà explicitement `F05_PRESENT_ACK_NOT_PROVEN` et ne doit pas être interprété comme une certification de la retraite graphique.

Le sélecteur G21 de `headless/CMakeLists.txt` choisit `gpu_vulkan.cpp` pour le profil sans GL et `gpu_gl_native.cpp` pour le profil PS5 avec GL ; `gpu_gl_host.cpp` est la variante hôte GL. Les deux méthodes `RequestComposite` et `WaitForComposite` sont **textuellement identiques** entre ces trois propriétaires et `gpu.cpp` au vendor `7ebfdf766ef363f7a5815cc84d5f01c8b0d6d9dc`. La comparaison a été faite par extraction et égalité exacte des corps depuis GitHub, après contrôle du CMake. Les méthodes sont donc concernées sur les deux profils, sous réserve des différences du scheduler, des files et des dépendances du reste de la classe.

### Reproduction locale exécutée (hors CI)

Les corps C++ de ces deux méthodes, copiés depuis `gpu.cpp` à `a8d76a64`, ont été compilés sans changement avec un témoin C++20, des fabriques de tâches et une notification Host1x simulées, et deux véritables threads hôtes. Le nouveau vendor conserve les mêmes corps et les propriétaires sélectionnés les reproduisent textuellement.

| Observation | GCC O0 | GCC O2 | Clang O0 | Clang O2 |
|---|---|---|---|---|
| `NO_FENCE_OWNER_PASS` | PASS | PASS | PASS | PASS |
| `WAIT_NOT_COMPOSITE_ACK_REPRODUCED` | Reproduit | Reproduit | Reproduit | Reproduit |
| `OFF_OWNER_COMPOSITE_REPRODUCED` | Reproduit | Reproduit | Reproduit | Reproduit |

Compilation avec `-Wall -Wextra -Werror -fsanitize=undefined -fno-sanitize-recover=all -pthread`. Le test reproduit une différence d'identité du thread exécutant `Composite` dans le cas différé. Ce n'est pas un test de Vulkan réel, de réentrance du kernel complet, ni un crash PS5 ; ne pas ajouter les reproductions au compteur des 40 qualifications positives COPY/MOVE. Aucune causalité NCES démontrée.

### Décision globale et garde-fous

Conserver le choix de descripteur COPY/MOVE par ABI tel que qualifié. La gestion des références IPC et la gestion du propriétaire de composition sont deux contrats distincts, qui doivent tous deux rester cohérents.

Pour la correction du runtime, adapter le principe upstream d'un transfert non bloquant vers le propriétaire GPU, et distinguer enregistrement, disponibilité des fences, consommation de l'image par le compositeur, et fin matérielle de la lecture. Ne pas modifier naïvement l'ordre de `ReleaseFramebuffersLocked`, ni remplacer le callback par `TickGPU(true)` : le `PushCommand` actuel peut attendre l'espace de la FIFO 256 même en asynchrone. Une attente depuis un producteur de fence que le GPU attend pourrait créer un cycle. Le mécanisme doit garantir ordre, réveil sans perte quand la FIFO est pleine, absence de blocage du producteur, annulation au shutdown et maintien des références jusqu'à consommation réelle. Le choix du mécanisme n'est pas validé ; aucun backport aveugle.

En fin de passe : moteur `4a557dc751b03f41421808103a250d9bb6ed1a4e`, vendor `7ebfdf766ef363f7a5815cc84d5f01c8b0d6d9dc`, TestBench `4382aefb35ee984f7cdedeeaa9b4512b7ac8c618`. Gitlink conforme. Le nouveau vendor modifie `gpu_vulkan.cpp` pour le compteur invité et ne change pas les deux corps examinés. Les CI des nouveaux HEAD sont en cours, build natif ignoré. Aucun commit, aucun build PS5, aucun workflow ajouté ou annulé par cette passe. Les anciens témoins GPU COPY restent à traiter séparément. La priorité est une correction causale et sûre du handoff, pas un nouveau lot de journaux.

## 12. Réponses IPC abandonnées : propriété MOVE jusqu'à destruction (candidat local)

### Révisions et preuve source

- Moteur : `4a557dc751b03f41421808103a250d9bb6ed1a4e`.
- Vendor : `7ebfdf766ef363f7a5815cc84d5f01c8b0d6d9dc` (gitlink conforme constaté précédemment, moteur inchangé).
- TestBench : `6a323b9f080552a9d10f7a0930f38ff12af5767a` ; [audit consolidé 47399354407](https://github.com/niakw/Encore-TestBench/actions/runs/47399354407) en cours sur la qualification Linux. Fast Gate / Source Preflight moteur et un run vendor également en cours. Aucun run lancé ou annulé par cette passe.

Le [transport HLE actif](https://github.com/niakw/Prospero.Eden-Encore-vendor/blob/7ebfdf766ef363f7a5815cc84d5f01c8b0d6d9dc/encore-active/eden/src/core/hle/service/hle_ipc.cpp#L288-L406) ferme et vide les références de `outgoing_move_objects` dans son garde de sortie, que la publication réussisse ou échoue. En revanche, le destructeur à la ligne 152 est encore `= default`. La liste de MOVE contient des pointeurs bruts ; détruire cette liste ne ferme pas ces objets. Le [service](https://github.com/niakw/Prospero.Eden-Encore-vendor/blob/7ebfdf766ef363f7a5815cc84d5f01c8b0d6d9dc/encore-active/eden/src/core/hle/service/service.cpp#L320-L325) saute la publication lorsque le système n'est plus alimenté ou la demande est différée. Les contextes sont détenus par `shared_ptr` dans `Session`. `KernelCore::Shutdown` appelle `CloseServices` avant de fermer le processus ; `ServerManager` arrête ses threads puis détruit les sessions. Le contexte contient un ScratchBuffer non copiable et possède un destructeur déclaré. La durée de vie complète sous concurrence n'a pas encore été exécutée dans le véritable kernel.

**Candidat :** fermer uniquement les MOVE encore détenus dans le destructeur, en conservant les COPY empruntés. Ne modifier aucun header IPC, ni le choix COPY/MOVE, ni le writer transactionnel. Le correctif ne doit s'appliquer qu'au transport actif qui vide déjà la liste après publication ; ne pas le recopier aveuglément vers le writer historique de `sources/eden`.

### Tests réellement exécutés dans le conteneur

Le corps complet de `WriteToOutgoingCommandBuffer()` a été recopié depuis la source vendor vérifiée, sans changement. Le test utilise des objets, des réservations de handles et une mémoire invitée simulés ; la fermeture effective du kernel n'est pas testée. Deux binaires (destructeur original et candidat) par configuration, GCC/Clang, `-O0`/`-O2`, `-Wall -Wextra -Werror -fsanitize=undefined -fno-sanitize-recover=all -pthread` : huit compilations/exécutions réussies.

| Scénario | Original (4 configurations) | Candidat (4 configurations) |
|---|---|---|
| Abandon réponse mixte, deux références MOVE du même objet et un slot nul | Référence non libérée 4/4 | PASS 4/4 |
| Abandon session créée, une seule référence transférable | Référence non libérée 4/4 | PASS 4/4 |
| Réponse publiée, fermeture handles puis contexte | PASS 4/4 | PASS 4/4 |
| Réservation partielle puis échec | PASS 4/4 | PASS 4/4 |
| Écriture TLS refusée | PASS 4/4 | PASS 4/4 |

Candidat : **20/20** observations positives sur cinq scénarios et quatre configurations. Original : huit reproductions attendues de références non libérées, douze vérifications positives. Les références COPY restent intactes et les MOVE ne sont pas fermés deux fois. Ce résultat n'est pas une validation du kernel Linux complet, de la fréquence du défaut dans NCES, ni une validation PS5. Le compteur historique 40/40 des témoins COPY/MOVE reste distinct de ce nouveau lot candidat.

### Décision / publication

Le patch `ENCORE_IPC_ABANDONED_MOVE_candidate.patch` est fourni à part, avec applicabilité vérifiée sur le contexte exact de la fonction (pas sur un checkout complet). Il reste **non intégré** : les CI et l'audit consolidé sont actifs, et une poussée moteur concurrente pourrait annuler Fast Gate/Preflight. Avant intégration, revérifier les HEAD/gitlink, les usages restants, et qualifier la fermeture complète du kernel avec le candidat. Ne pas utiliser ce correctif comme preuve de résolution du blocage graphique NCES. Le handoff de composition et la FIFO pleine restent des problèmes de coordination distincts non corrigés.

## 13. Actualisation du 4 décembre — intégration et qualification CI

Cette section remplace le statut « candidat non intégré » de la section 12 ; celle-ci est conservée comme historique.

- Moteur : `7ec2093d19d71cf9c77314a8bdbe04370c21814a` (15 workflows réussis, build PS5 ignoré).
- Vendor : `2ad779f6909e31b98d7011f6f7020411b764ee71` (3 workflows réussis). Gitlink moteur vérifié conforme.
- TestBench : `108af3c40ef4a0e7b3ce6a95dcf3a1c56061eeb5` (rapport publié).
- La correction de durée de vie des références MOVE non publiées est intégrée sur main. Aucun nouveau patch ni build déclenché pendant cette vérification.

### Qualification IPC : résultats des journaux CI

[Run 47402888654](https://github.com/niakw/Encore-TestBench/actions/runs/47402888654), TestBench `d29b43899855d151fcdd3d51e785c2fddfe61240`, vendor `2ad779f6909e31b98d7011f6f7020411b764ee71` vérifié dans le journal du job intégré.

| Groupe | Observations positives | Job |
|---|---:|---:|
| Lecture du contrat client | 4/4 | 145285713246 |
| VI2 | 8/8 | 145285713215 |
| Syncpoint et GPU | 16/16 | 145285712399 |
| Chaîne IPC et durée de vie | 32/32 | 145285713071 |
| Total | 60/60 | 4/4 jobs |

Les 20 observations supplémentaires concernent cinq scénarios de durée de vie et quatre configurations de compilation. Les 40 observations précédentes ont été rejouées ; elles ne sont pas additionnées une seconde fois. Tests hôtes sur méthodes extraites et environnement partiellement simulé, pas 60 jeux ni 60 validations console.

### Qualification intégrée : résultat indépendant

[Rapport 47402888754, tentative 2](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47402888754-2.md) : même couple moteur/vendor que ci-dessus. Liaison du runtime Linux, exécution invitée SM/FS, arrêt propre et image Vulkan non uniforme du témoin 2048 NS1 réussis. NCES NS2 : timeout de 30 secondes ; cause non établie. Les autres jeux sont hors périmètre de cette passe. La compatibilité des jeux commerciaux et du matériel PS5 demeure non validée.

Décision : conserver les contrats par fonction et éviter une conversion COPY/MOVE globale. Ne pas répéter le même audit sans changement pertinent ni attribuer le blocage graphique à COPY/MOVE en l'absence de preuve. Prochaine validation utile : distinguer, dans le runtime réel, la production, la composition et la capture d'une image NS2. Aucun nouveau résultat console.

## 14. Qualification graphique intégrée — F07 et frontière de restitution

La qualification IPC reste à 60/60 observations hôtes. Le nouveau témoin moteur GPU 12 a également fourni quatre résultats positifs dans le run 47432948456 ; ces résultats redondants ne sont pas ajoutés au total. Le témoin GPU 22 a nécessité la suppression d'une constante inutilisée (Clang -Werror) ; sa nouvelle exécution complète n'est pas encore confirmée.

### Preuves réelles avant/après F07

- Avant F07 : moteur `2f890ce814ce598f559c56a977a241405e54bbd3`, vendor `d04cd7a6aaf5965d3c775223d1d13e42c951819e`. [Rapport tentative 2](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47434626856-2.md) ; [artefact 15894063559](https://github.com/niakw/Encore-TestBench/actions/runs/47434626856/artifacts/15894063559).
- Après F07 : moteur `724ed5ae876fd981b6c143aa6a8faa085aa140d3`, vendor `0eccabc2be80d62cff528a93a72c99b1989c2bc6`. [Rapport tentative 3](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47434626856-3.md) ; [artefact 15896474373](https://github.com/niakw/Encore-TestBench/actions/runs/47434626856/artifacts/15896474373).
- Vérification locale des manifestes : 12/12 empreintes SHA-256 concordantes par archive, sans troncature par TestBench pour ces flux. Les limites de production du logger et les arrêts brutaux demeurent distincts de la conservation des fichiers.

| Marqueur effectivement observé | Avant : normal | Avant : replay | Après : normal | Après : replay |
|---|---:|---:|---:|---:|
| Activations VSync du compositeur | 1766 | 1756 | 1766 | 1756 |
| Demande VI2 / buffer accepté | 1 | 1 | 1 | 1 |
| Framebuffer acquis | 1 | 1 | 1 | 1 |
| Attente précédente entrée / retour | 1454 / 1454 | 1446 / 1446 | 1452 / 1452 | 1441 / 1441 |
| Présentation swapchain retournée | 1 | 1 | 1 | 1 |
| Demandes de capture | 2 | 2 | 2 | 2 |
| Callback capture, pixels RGB uniformes | 1 | 1 | 1 | 1 |
| Composition sans nouveau buffer | 1453 | 1445 | 1451 | 1440 |
| Réponses IPC journalisées (plafond 256) | 256 | 189 | 188 | 256 |

Une présentation Vulkan est effectivement retournée, mais aucun framebuffer invité non uniforme n'est attesté. La capture NCES reste TIMEOUT ; le témoin NS1 2048 réussit avant et après. Les 542 erreurs de création de périphérique caméra sont également présentes dans le témoin NS1 réussi : elles ne discriminent pas le blocage. Les 13 commandes VI2 observées sont identiques dans les quatre flux IPC ; aucune seconde demande de présentation, ni lecture ultérieure de disponibilité/notification n'est enregistrée. Les traces IPC bornées ne démontrent pas l'absence exhaustive d'appels.

La [Fast Gate 47438581768](https://github.com/niakw/ProsperoEden-Encore/actions/runs/47438581768), job 145410053590, confirme 8/8 observations F07 (fraîcheur et repli en cas de handle Vulkan invalide, O0/O2 sous les configurations portable et native simulée). Ne pas les assimiler à des validations PS5. Conserver F07, qui aligne les contrats de fraîcheur sans prouver un gain NCES.

### Suite ciblée

Les six marqueurs de restitution des buffers et le correctif du reçu historique TIR sont préparés dans les candidats vendor `76dfe1306dc2796e755f23248ad54487ada2be68` et moteur `1496c75e81546435acb60e22ca2bb5f61ede010e`. À la rédaction, le Source Preflight 47438581387 est toujours actif ; les candidats ne sont pas publiés. La nouvelle frontière doit distinguer libération du buffer, restitution de disponibilité et reprise invitée. Aucun build PS5, aucun résultat console, aucune nouvelle modification fonctionnelle de COPY/MOVE. Les écarts TIC, BufferCache et ASTC restent ouverts ; aucun candidat supplémentaire de l'autre conversation n'a été retrouvé pour ces trois domaines.

## 15. Restitution VI2 — correction runtime et résultat intégré

Le run [47434626856 tentative 4](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47434626856-4.md), moteur `6ddf13306e8069d4e23603d7069d1615c2bacac1`, vendor `76dfe1306dc2796e755f23248ad54487ada2be68`, établit que le buffer est libéré puis détaché, mais jamais rendu disponible par VI2.

Le correctif runtime publié dans le couple moteur `fa5eb498f7370db4eed801107be3e02dae53c4a8` / vendor `bcce46b9919941658a566b171d4e96e1e1cc45b0` utilise le compteur GPU de retraite effectif pour la restitution VI2, sans changer les autres requêtes NVDRV. Il conserve les contrôles de validité et de réservation et le contrôle de tous les fences. Le [témoin vendor 47448425492](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/47448425492), job 145443725461, confirme quatre exécutions GCC/Clang O0/O2 sous UBSan et le maintien du contrôle de bornes de Fence.

| Marqueur NCES | Avant normal | Avant replay | Après normal | Après replay |
|---|---:|---:|---:|---:|
| Buffer libéré | 1 | 1 | 1 | 1 |
| Buffer détaché | 1 | 1 | 1 | 1 |
| Poll de restitution en attente | 24238 | 23943 | 66 | 84 |
| Disponibilité restituée | 0 | 0 | 1 | 1 |
| Lecture des notifications | 0 | 0 | 0 | 0 |
| Demande de présentation | 1 | 1 | 1 | 1 |

La [tentative 5](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47434626856-5.md) et son [archive 15901284686](https://github.com/niakw/Encore-TestBench/actions/runs/47434626856/artifacts/15901284686) démontrent la correction du sous-contrat de restitution. Les 12 flux disponibles ont une empreinte conforme et ne sont pas tronqués par TestBench. Le témoin NS1 2048 produit une image non uniforme, NCES reste TIMEOUT. La reprise du rendu invité n'est pas démontrée ; la présentation suivante n'est pas demandée dans les marqueurs. Ne pas confondre signalement de disponibilité côté service et consommation de la notification par l'invité.

Les cinq workflows vendor et le CodeQL sont verts sur ce couple. Le Source Preflight moteur échoue uniquement dans un ancien témoin C++ de réservation qui extrait une méthode supplémentaire ; son environnement simulé est adapté pour conserver les contrôles de mutex existants et exercer la nouvelle méthode. Aucun nouveau résultat console. Le choix COPY/MOVE n'est pas modifié ; aucune nouvelle campagne identique TestBench n'est nécessaire pour une modification de témoin uniquement.
