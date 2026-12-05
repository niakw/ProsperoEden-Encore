# Eden Encore — Comparatif runtime restant, ligne par ligne — NS2 puis NS1

**Document 2/2 — complément complet du comparatif principal du 26 novembre 2026**

Ce document complète, sans le remplacer :

- [EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md](./EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md)

Il reprend les huit zones volontairement laissées hors du premier document et les traite selon la même méthode : **source réellement compilée → fonction/contrat → Encore ↔ Lichii ↔ EglantinePS5 ↔ référence indépendante lorsque pertinente → écart exact → portée causale**.

Ce document **n'est pas** une liste de huit bugs démontrés. Une différence de code peut être :
- une correction/hardening Encore ;
- une stratégie différente mais cohérente ;
- une divergence ABI réelle ;
- une divergence de compatibilité plausible ;
- ou un défaut causal seulement si une trace console l'établit.

---

# 0. Photographie exacte et dépôts comparés

## 0.1 Révisions de livraison Encore

Contrôles effectués le **26 novembre 2026** :

- 🟢 **2026-11-26 — moteur `main` contrôlé :** `64e1a743e889739bd76eb545e24da00fb6ced8d2`.
- 🟢 **2026-11-26 — gitlink `vendor` contrôlé :** `9de08e4f4bbb903e25f330dde7b8185e19e078a1`.
- 🟢 **2026-11-26 — vendor `main` contrôlé :** `9de08e4f4bbb903e25f330dde7b8185e19e078a1`.
- 🟢 **2026-11-26 — cohérence gitlink/vendor contrôlée :** le moteur épingle exactement le HEAD vendor comparé.

Les conclusions de ce document sont donc rattachées au couple :

> **Encore moteur `64e1a743` + vendor `9de08e4f`**

🟢 **2026-11-26 — contrôle de continuité après commits concurrents :** `main` a avancé à
`96ff6a6c208765e15d4da8cc2923e4cf156c4a42`, avec gitlink vendor toujours
`9de08e4f4bbb903e25f330dde7b8185e19e078a1`. Les trois sélecteurs de build
comparés n'ont pas dérivé : `headless/CMakeLists.txt` = `036767a2...`,
`headless/gpu_native_observability.cmake` = `21372135...`,
`headless/vulkan.cmake` = `a597985b...`. Les conclusions runtime ci-dessous
restent donc applicables au HEAD contrôlé ; le déplacement de HEAD ne vaut pas
nouvelle validation console.

## 0.2 Révisions upstream réellement lues

| Dépôt | Branche / SHA comparé | Rôle |
|---|---|---|
| **Lichii** | `nx2@0288882f36692a94b56fa85177abdad0ec8be59d` | référence émulation NS2 principale |
| **EglantinePS5** | `main@75a552ff945521eb31adf34f34ccb73a003809dc` | référence PS5 + arbre Eglantine embarqué |
| **nxnative** | `main@35fea5c2ee781689ff224e614a8da71867a571bf` | oracle indépendant ciblé pour codec/audio/SDK NS2 ; `dm/host/hle_codec_video.c` reste blob `9b57466f...` |
| **Eden vendor source** | inclus dans `9de08e4f` | baseline NS1 et propriétaires non remplacés |

🟢 **2026-11-26 — contrôle des HEAD upstream effectué.**

EglantinePS5 embarque son code émulateur sous `Eglantine/`; les chemins ci-dessous l'indiquent explicitement.

## 0.3 Signification des marques

| Marque | Signification |
|---|---|
| 🟢 **date** | contrôle de code/contrat réellement effectué à cette date |
| **PARITÉ** | même contrat utile, même si les commentaires/instrumentations diffèrent |
| **HARDENING ENCORE** | Encore est plus strict ou plus sûr que l'upstream comparé |
| **DIVERGENCE CONFIRMÉE** | comportement/code/ABI différents ; causalité console non présumée |
| **CANDIDAT P0/P1** | divergence qui mérite d'être testée si la signature correspond au log |
| **NON CAUSAL À CE STADE** | aucune preuve console ne relie encore l'écart au symptôme |
| 🔴 | réservé à une causalité démontrée par trace/test représentatif ; **aucun nouvel item de ce document n'est marqué rouge sans cette preuve** |

---

# 1. Sources réellement sélectionnées avant comparaison

Le premier risque d'un comparatif multi-repos est de comparer un fichier qui n'est jamais compilé. La sélection native PS5 a donc été recontrôlée avant le diff.

## 1.1 CMake / overlays Encore

🟢 **2026-11-26 — `headless/CMakeLists.txt` contrôlé au moteur `64e1a743`.**

Le fichier actif a le blob Git `036767a2859ce7cb1944673682ac8229da0b2c4e` et sélectionne notamment :

| Domaine | Propriétaire réellement sélectionné |
|---|---|
| NS2 GPU puller | `vendor/encore-active/ns2-runtime/gpu_dispatch/video_core/engines/puller.cpp` |
| NS2 Graphics Supervisor | arbre `vendor/encore-active/ns2-runtime/graphics_supervisor/` |
| NS2 kernel wait64 | arbre `vendor/encore-active/ns2-runtime/kernel_wait64/` pour les propriétaires remplacés |
| Early HLE NS2 | overlays `vendor/encore-active/ns2-runtime/hle/` |
| TextureCache NS2/PS5 | propriétaire `vendor/encore-active/ns2-astc/` sélectionné par la chaîne Vulkan |
| shader Maxwell maintenu | plusieurs TU/headers `vendor/encore-active/eden-shader/` substitués explicitement |
| pipeline Vulkan PS5 | `vendor/encore-active/eden-vulkan/vk_pipeline_cache_cost.cpp` |

🟢 **2026-11-26 — `headless/gpu_native_observability.cmake` contrôlé**, blob `213721354b8d986f15355397dd7a36af2a067908`.

Il sélectionne **`fermi_2d_observed.cpp`** et ne sélectionne pas un `fermi_2d_experimental.cpp`.

🟢 **2026-11-26 — `headless/vulkan.cmake` contrôlé**, blob `a597985b716fe4340157c7e717f04e2bd08641d5`, avec sélection du propriétaire TextureCache NS2/ASTC.

## 1.2 Cas particulier audio

🟢 **2026-11-26 — propriétaire audio final contrôlé.**

La chaîne est en deux temps :

1. le graphe NS2 apporte `nx2_audio_user_client.h`, Sysmix et les interfaces NS2 depuis le vendor ;
2. sur PS5, `headless/CMakeLists.txt` retire le TU audio partagé et le remplace par **`headless/r23_audren_debug_ps5.cpp`**.

Le TU final a le blob `0fff4af935ad9b1b8afa34c953e70a16fb0310ad`. Il conserve les enregistrements NS2 et inclut le header `core/hle/service/audio/nx2_audio_user_client.h`. Les différences de `INx2AudioUserClient` analysées en R-06 sont donc bien visibles par le runtime compilé.

---

# 2. Résumé des huit zones après comparaison

| ID | Zone | Contrôle effectué | Verdict source | Causalité actuelle |
|---|---|---|---|---|
| R-01 | Host1x VIC/NVDEC/CDMA | 🟢 2026-11-26 | surtout **HARDENING ENCORE** ; VIC diffère sur validation/format | pas de cause P0 démontrée |
| R-02 | C797/C7C0/C7B5 / Maxwell3D | 🟢 2026-11-26 | **DIVERGENCE ARCHITECTURALE CONFIRMÉE** : alias legacy upstream vs identité Ampere native Encore | P0 conditionnel à la méthode/attente observée |
| R-03 | formats/tiling/swizzle/Fermi2D | 🟢 2026-11-26 | Encore couvre plus de copies, mais **fail-closed format inconnu incomplet** vs upstream | candidat P1 si format non nul inconnu/copie fautive observé |
| R-04 | KProcess/KThread/SVC/scheduler | 🟢 2026-11-26 | **PARITÉ** principale + saturation timeout Encore | non causal sans wait/deadlock de log |
| R-05 | video pools 991/911/912 | 🟢 2026-11-26 | **DIVERGENCE ABI/LAYOUT CONFIRMÉE** | candidat P0 fort si 991/911 est atteint |
| R-06 | audio | 🟢 2026-11-26 | **DIVERGENCE DE CONTRAT CONFIRMÉE** dans `aud:u` | P0 conditionnel si le boot/stall passe par aud:u |
| R-07 | SM/LM/NIFM/ACC/AM | 🟢 2026-11-26 | tables largement alignées ; cmd 40 AM volontairement plus riche ; cmd 60 **parité ABI** | seulement par commande exacte de log |
| R-08 | FC27 shader Maxwell | 🟢 2026-11-26 | architecture pipeline/cache très divergente ; Encore possède ses correctifs PS5 | P1 seulement avec hash/scène A/B |

---

# 3. R-01 — Host1x au-delà des syncpoints : CDMA / Control / NVDEC / VIC

## 3.1 Fichiers comparés

| Composant | Encore | Lichii | EglantinePS5 |
|---|---|---|---|
| CDMA | `encore-active/eden-core/src/video_core/cdma_pusher.cpp` — blob `91ace41154430a718cd163ceacd45b9607b63d43` | `src/video_core/cdma_pusher.cpp` — `d04b73877936b207fd5b8bd8b49ce41bbce67b0a` | `Eglantine/src/video_core/cdma_pusher.cpp` — **même blob `d04b738...`** |
| Host1x Control | `encore-active/eden-core/src/video_core/host1x/control.cpp` — `fcbf4e092f054724b9fd4731c8dfec9917cea27a` | `src/video_core/host1x/control.cpp` — `c65e8a...` | `Eglantine/src/video_core/host1x/control.cpp` — `494a100...` |
| NVDEC classique | `encore-active/eden-core/src/video_core/host1x/nvdec.cpp` — `c83ac982...` | `src/video_core/host1x/nvdec.cpp` — `2d293de...` | `Eglantine/src/video_core/host1x/nvdec.cpp` — `5dbc6a...` |
| VIC | `encore-active/eden-core/src/video_core/host1x/vic.cpp` — `178d361...` | `src/video_core/host1x/vic.cpp` — `71ba8ef...` | `Eglantine/src/video_core/host1x/vic.cpp` — `1a89f3d...` |

🟢 **2026-11-26 — les quatre familles ont été lues et comparées au niveau de leurs fonctions de dispatch/exécution.**

## 3.2 `CDmaPusher::ExecuteCommand`

### Lichii / Eglantine

Les deux fichiers sont byte-identiques. Le chemin :
- décode la commande Host1x ;
- écrit la méthode dans le tableau de registres ;
- route vers Control/NVDEC/VIC ;
- traite les incréments de syncpoint et les séquences SetMethod/Mask/Immediate.

### Encore

Encore conserve cette logique mais ajoute deux protections visibles :

1. la commande Control reçoit un **`std::stop_token`** et peut donc interrompre proprement une attente pendant la fermeture ;
2. une méthode au-delà de `ThiRegisters::NUM_REGS` est refusée avant l'écriture de registre.

**Verdict : HARDENING ENCORE.**
Aucun manque fonctionnel Lichii/Eglantine n'est identifié ici. Le stop token est au contraire cohérent avec l'objectif de ne pas laisser un worker Host1x bloqué pendant le teardown.

## 3.3 `Control::ProcessMethod`

Le différentiel utile est le même : Encore propage le stop token vers la primitive d'exécution/attente, Lichii et Eglantine utilisent la signature historique.

**Verdict : HARDENING ENCORE / PARITÉ fonctionnelle hors teardown.**

## 3.4 `Nvdec::Execute`

Les corps utiles sont fonctionnellement équivalents pour le **NVDEC classique** :
- moteur désactivé → temporisation courte ;
- H.264 / VP8 / VP9 → decode ;
- codec inconnu → erreur.

Le support NS2 récent ne doit pas être déduit de ce seul fichier : Encore possède par ailleurs sa chaîne de décodeur NS2 native, tout comme les références NS2 ont des chemins supplémentaires.

**Verdict : aucun écart P0 démontré dans `Nvdec::Execute` classique.**

## 3.5 `Vic::Execute`

Encore est sensiblement plus défensif :

| Contrat | Encore | Lichii/Eglantine |
|---|---|---|
| taille de surface | plafond pixels/octets avant allocation | validation plus légère |
| dimensions/fields | validation avant conversion | moins de gardes |
| format pixel inconnu | saute la surface non décodable | le chemin historique peut continuer plus loin |
| YUV420P/NV12 supportés | oui | oui |
| diagnostics bornés | oui | différents/absents |

**Verdict : HARDENING ENCORE**, avec une différence sémantique possible pour un format VIC non pris en charge. Elle ne devient candidate que si un log de DK/MKW/Pokopia/Z-A montre précisément ce format/moteur.

## 3.6 Conclusion R-01

🟢 **2026-11-26 — R-01 contrôlé.**

Le reste Host1x n'est plus un « trou inconnu » général : le dispatch CDMA, Control, NVDEC classique et VIC ont été comparés. La prochaine comparaison doit être déclenchée **par une méthode Host1x précise du log**, pas par un nouvel audit intégral.

---

# 4. R-02 — C797 / C7C0 / C7B5 et méthodes GPU Ampere

C'est la plus forte divergence d'architecture observée dans ce document.

## 4.1 Propriétaires

| Dépôt | Fichier | Blob |
|---|---|---|
| Encore | `encore-active/ns2-runtime/gpu_dispatch/video_core/engines/puller.cpp` | `576a9d697da398aa6f42901b1764aa7574155411` |
| Lichii | `src/video_core/engines/puller.cpp` | `94409941ec81cac7e2fbf6ec0c0011e84e6b8e64` |
| EglantinePS5 | `Eglantine/src/video_core/engines/puller.cpp` | `3349deabc3a0e5908303c22a0651c16ea5bd6aa5` |

🟢 **2026-11-26 — `ProcessBindMethod`, `CallEngineMethod` et sémaphores comparés.**

## 4.2 Bind des classes

### Lichii / Eglantine

Les classes Ampere sont converties immédiatement vers les propriétaires historiques :

| Classe invitée | Alias |
|---|---|
| `0xC797` AMPERE_B | `MAXWELL_B` |
| `0xC7C0` AMPERE_COMPUTE_B | `KEPLER_COMPUTE_B` |
| `0xC7B5` AMPERE_DMA_COPY_B | `MAXWELL_DMA_COPY_A` |

Après le bind, le `bound_engine` contient donc l'identité legacy et les méthodes passent essentiellement dans les moteurs existants.

### Encore

Encore **ne détruit pas l'identité de classe Ampere** :

- `C797` reste C797 dans `bound_engines` ;
- `C7C0` reste C7C0 ;
- `C7B5` reste C7B5 ;
- le registre `NativeGpuChannelRegistry` vérifie que le canal appartient réellement au contexte NS2 natif ;
- les binds graphics/compute sont enregistrés avant exposition au GPFIFO ;
- une classe native invalide retire/refuse le canal au lieu de continuer dans l'ancien propriétaire.

**DIVERGENCE CONFIRMÉE :** upstream = **alias de compatibilité**, Encore = **identité Ampere authentifiée + propriétaire legacy sous-jacent**.

Cette divergence est volontaire et permet à Encore de ne pas appliquer aveuglément des méthodes Maxwell lorsque les sémantiques Ampere diffèrent.

## 4.2.1 Classe 0 : désappairage natif corrigé (26/11)

🟢 **26/11/2026 — contrat C++ réellement sélectionné contrôlé à la ligne :** Encore vendor `b62f36238ca154a0e6ada2be9c65ffb0b5981d97`, moteur/gitlink `983704ebe42903eef9e10bbc194c8510b45caf76`; comparé à `Lichii/src/video_core/engines/puller.cpp` et `EglantinePS5/Eglantine/src/video_core/engines/puller.cpp`. Cette pastille certifie **la lecture du code et le correctif**, ni le build PS5 ni un résultat console.

**Ancien défaut avéré :** les deux upstream interceptent `SET_OBJECT(0)` sur un canal NS2/Ampere et le traitent comme un unbind non fatal. Encore révoquait déjà les propriétaires Ampere, mais la classe `0` tombait ensuite dans le `default` et déclenchait `FailNativeSubmission("Native GPFIFO SET_OBJECT class unsupported")`, empoisonnant toute la session GPU.

**Correction runtime active :** après `retire_native_3d()` et `retire_native_compute()`, `Puller::ProcessBindMethod` reconnaît **uniquement** `engine == 0 && IsNative(channel)`, vide le pointeur du sous-canal par `BindSubchannel(nullptr, ..., EngineTypes::Nv01Timer)` puis retourne sans faute globale. Les classes non nulles inconnues continuent de déclencher l'échec fatal ; NS1 conserve son ancien chemin. Le vendor ajoute un témoin source dans `tests/ns2_gpu_identity_mapping_source.py`, et le moteur `386724aa92dc622bb87180699a8ea1d8294fcbc1` ajoute l'exécution hôte C++ (graphics puis compute, `-O0/-O2`, compilation PS5 simulée). Résultats CI de cette dernière révision **encore à vérifier**.

**Portée : P0 candidat causal lorsque le GPU invité émet réellement un unbind 0.** Rien dans les anciennes traces MKW n'atteste qu'une instruction `SET_OBJECT(0)` a été exécutée. Le signal `VI 2114-0010` survient dans la séquence GSV/VI2 *avant* soumission GPU invitée enregistrée : **ne pas le déclarer résolu par ce correctif**. Aucune première frame PS5 ni gameplay validés.

## 4.3 C797 : `CallNative3D`

Encore possède une fonction absente de Lichii/Eglantine :

- upload/bind du MME Ampere ;
- conservation de RAM MME ;
- FIFO macros `0xE00..0xEFF` ;
- validation des adresses de lecture GMMU ;
- staging des écritures de registres ;
- refus du macro/canal en cas de séquence invalide ;
- fallback vers `Maxwell3D::CallMethod` seulement pour les méthodes dans la plage compatible.

Lichii/Eglantine n'ont pas cette couche : C797 ayant été aliasé en Maxwell, la méthode part directement vers le moteur Maxwell.

**Verdict : DIVERGENCE ARCHITECTURALE CONFIRMÉE, causalité non déterminée.**

## 4.4 C7C0 : compute

Encore sépare explicitement certains contrats Ampere :

- méthodes de lancement/QMD autour de `0xAE / 0xAF / 0xB0` ;
- `0x107` inline QMD ;
- `0x6C3` report semaphore ;
- le commentaire/code refuse d'interpréter automatiquement le PCAS Ampere comme le lancement QMD Maxwell historique.

Lichii/Eglantine aliasent C7C0 vers KeplerCompute puis utilisent le chemin legacy.

**Verdict : DIVERGENCE CONFIRMÉE.**
Un diff méthode par méthode devient causal seulement si le log donne la dernière méthode C7C0 exécutée avant le gel.

## 4.5 C7B5 : DMA

Les deux stratégies convergent davantage : le moteur sous-jacent est MaxwellDMA. Encore ajoute cependant la condition de canal natif vivant avant le dispatch.

**Verdict : parité de moteur + contrôle d'ownership Encore.**

## 4.6 Sémaphores : différence de progression majeure

### Lichii / Eglantine

Leur `ProcessSemaphoreExecute` :
- RELEASE → programme l'écriture/fence ;
- ACQUIRE → vide les fences nécessaires, lit la valeur ;
- si la condition n'est pas satisfaite, loggue un warning borné puis **continue**.

### Encore

`ProcessNativeSemaphoreExecute` :
- valide que l'adresse GPU est réellement mappée ;
- exige un backing CPU lorsqu'il est nécessaire à la publication ;
- capture génération processus + génération canal ;
- après retirement GPU, refuse de publier dans une nouvelle allocation réutilisant la même VA ;
- pour un ACQUIRE non satisfait, conserve un **`pending_native_acquire`** et ne traite pas la suite comme si l'attente avait réussi.

**DIVERGENCE CONFIRMÉE ET IMPORTANTE :**
- Lichii/Eglantine privilégient la progression/compatibilité ;
- Encore modélise une vraie attente et interdit un faux succès.

Cela **ne signifie pas** qu'Encore doit copier le « continue » upstream : cela pourrait masquer une synchronisation réellement manquante et produire corruption/fences contrefaites. En revanche, si un jeu reste figé sur un `pending_native_acquire`, il faut immédiatement rechercher **le producteur attendu, l'adresse et la valeur de release**.

**Précision importante :** Lichii/Eglantine possèdent bien un
`pending_acquire` / `ResumeAcquire` pour l'autre chemin de sémaphore
(`ProcessSemaphoreTriggerMethod`). Cette présence ne contredit pas le diff
ci-dessus : la divergence documentée ici est spécifique au
**`ProcessSemaphoreExecute` Ampere**, qui continue après comparaison non
satisfaite dans les deux upstreams contrôlés.

## 4.7 Conclusion R-02

🟢 **2026-11-26 — R-02 contrôlé au niveau bind + dispatch + sémaphore.**

**Action causale recommandée à partir des logs :**
- dernier engine/method = C797 → comparer cette méthode dans `CallNative3D` ;
- dernier engine/method = C7C0 → comparer QMD/PCAS précis ;
- dernier événement = native acquire → retrouver le release/producteur, ne pas neutraliser l'attente au hasard.

---

# 5. R-03 — Formats image, tiling, swizzle, TextureCache et Fermi2D

## 5.1 Propriétaires comparés

| Domaine | Encore | Lichii | EglantinePS5 |
|---|---|---|---|
| Fermi2D | `encore-active/eden-core/src/video_core/engines/fermi_2d_observed.cpp` blob `4be53f7b3ec2daf06b54dacc4d77dc4b75e9db05` | `src/video_core/engines/fermi_2d.cpp` blob `406e41d6a20221f1221d86d2a20eafcb9ca1a206` | `Eglantine/src/video_core/engines/fermi_2d.cpp` blob `5e29f954a6eb1f036891488224fe425f51ef90c6` |
| software blitter | `encore-active/eden-core/src/video_core/engines/sw_blitter/blitter.cpp` blob `d5a5436cdc2414c53834a886cdaa4578b4dc8a94` | `src/video_core/engines/sw_blitter/blitter.cpp` blob `e43a4e9f6b75494a25cbeab992701e553b9fd8f3` | `Eglantine/.../sw_blitter/blitter.cpp` blob `e72284d3f84fc3d84e738e00738b9982087cb702` |
| surface format | vendor `sources/eden/src/video_core/surface.cpp` blob `4603870bfa292f1ccbb678712d344cd44452b11e` | `src/video_core/surface.cpp` blob `9ce8bec55d378344a962c70252354c08983ab8ec` | `Eglantine/src/video_core/surface.cpp` blob `da57da6917774e44167129fd03ac8233e97d9b43` |

🟢 **2026-11-26 — Fermi2D, software blitter et conversion de formats contrôlés.**

## 5.2 Fermi2D : Encore n'est pas simplement « en retard »

Lichii/Eglantine refusent encore plusieurs formes dans leur chemin direct :
- layers source/destination non nuls ;
- clipping dans certaines formes ;
- opérations autres que SrcCopy.

Encore traite déjà davantage de cas :
- layers pitch-linear validés ;
- certaines tranches de volumes block-linear ;
- clipping destination avec recalcul des coordonnées source ;
- contrôles d'overflow/adresses/tailles ;
- garde spécifique contre `RenderTargetFormat::NONE`.

**Verdict : Encore a une couverture de copie plus large sur plusieurs contrats.**

## 5.3 Différence importante : format inconnu « fail closed »

Lichii et Eglantine ont introduit `TryPixelFormatFromRenderTargetFormat` :
- un format reconnu → PixelFormat ;
- un format non reconnu → absence de valeur ;
- Fermi2D/software blitter peuvent alors **refuser la copie** au lieu d'inventer une interprétation.

Encore, dans le `surface.cpp` actuellement épinglé :
- n'a pas cette API optionnelle ;
- le chemin historique signale le format non implémenté puis retourne encore `A8B8G8R8_UNORM` comme fallback générique.

Encore protège déjà explicitement le cas `NONE/0` dans `fermi_2d_observed.cpp`, mais **un autre format non nul non reconnu** peut encore tomber sur le fallback générique.

Le software blitter confirme le différentiel :
- Encore blob `d5a543...` : pas de `TryPixelFormatFromRenderTargetFormat`;
- Lichii blob `e43a4e...` : API `Try...` présente ;
- Eglantine blob `e72284...` : API `Try...` présente.

**DIVERGENCE CONFIRMÉE — candidat P1.**

Elle ne devient une correction prioritaire que si une trace identifie :
- un format non nul inconnu ;
- utilisé par Fermi2D/software blit/TextureCache ;
- et relié à l'image/HUD/textures fautifs.

Le `format=0` déjà observé historiquement ne suffit pas à prouver cette cause, car le Fermi2D maintenu d'Encore possède désormais une garde dédiée pour `NONE`.

## 5.4 Native tiling / block depth

Le software blitter Encore conserve le traitement `UsesNativeTiling` et les champs de block depth. Lichii possède également cette propagation ; Eglantine au SHA comparé n'expose pas exactement le même marqueur dans ce fichier.

**Verdict : pas de manque global « native tiling absent » dans Encore.**

## 5.5 TextureCache

Le propriétaire PS5/NS2 est le fork maintenu `encore-active/ns2-astc`, et non le seul fichier Eden source. Les correctifs déjà présents couvrent notamment les tranches block-linear qualifiées et des copies cross-format multi-couches.

Ce document ne transforme pas les autres formes non qualifiées en bugs :
- aliases complexes ;
- 3D partielles/scalées/filtrées ;
- formats non observés ;
- publication d'une image dont la ressource exacte n'a pas été suivie.

## 5.6 Conclusion R-03

🟢 **2026-11-26 — R-03 contrôlé.**

Le point concret restant n'est pas « Fermi2D manque tout » ; c'est surtout **le traitement fail-closed des formats non reconnus**, plus les formes de copies qui devront être ouvertes seulement quand une frame/ressource précise les désigne.

---

## 5.7 R-03 : complément causal de layout GSV (26/11)

### 🟢 2026-11-26 — Contrat GSV 435/1510/429 relu contre Lichii/Eglantine et traces PS5

**Provenance vérifiée :** capture PS5 moteur `68122b0bf143dd0a73562796f48cfdee179f9576` (pas la révision actuelle), GSV `1510` répété puis `435 → 423 → 429 → 315` plusieurs fois sur **Mario Kart World** ; `gpu_submit_sample=0` et `guest_frame_handoff=0` à 10/30 secondes. La capture **ne contient pas les 16 mots de préférence ni les codes retour GSV** : impossible de prouver que le titre demandait format 5 ou count 0.

Contrat comparé, sans backport aveugle :
- Lichii `zortos293/Lichii`, `src/core/hle/service/nx2_image_layout.h` blob `4160aeb42306ee058c6100e018ae220c220e5361`, GSV blob `7321dfd01092ac717db0b1a289119ce17db1ae9d`.
- EglantinePS5 `heydemoura/EglantinePS5`, `Eglantine/src/core/hle/service/nx2_gsv.h` blob `15c425ab929059119915a4e615bba55fb8f05ca6`.
- Avant correction Encore : helper `native_image_layout.h` blob `84217f9b62f64e9a48305c29cae7f320f5332d19`, GSV `graphics_supervisor.cpp` blob `e10e0d333c3b0b6615f9c311c85fb3217134fe6a`.

**Écart avéré dans le code :** upstream calcule 8 octets/pixel pour le format RGBA16F (identifiant 5) et normalise `count=0` à une image ; Encore refusait format 5 et count 0. **Correctif runtime ciblé**, vendor `240550925b0ef097c24c3035c063bdceadd872de` : helper blob `2bacc8ebdc1c09cd96a7c83d26f57035619f622c`, GSV blob `634f7a6fc5d27e13b39360c2d28ec961c4f36236`. GOB pitch minimum calculé selon 4/8 bpp, compte normalisé à 1, contrôle `size <= backing`, pin NVMap, AS/ownership et rollback conservés. Un témoin Clang/GCC/UBSan du **vrai header actif** a été ajouté au test hôte existant `tests/ns2_gpu_identity_mapping_source.py` ; résultat CI à contrôler. 🟢 marque **le contrôle source du 26/11**, pas un test PS5 réussi, et n'établit pas que la divergence bloque le titre dans cette capture.

**Priorité de suite :** vérifier la première admission GPFIFO NS2 et le retour précis des commandes 435/423/429/315 ; ne pas inventer de soumission ni considérer l'écran de chargement comme une frame invitée.

## 5.8 VI2/GSV — constat P0 MKW 2114-0010 (26/11)

### Contrôle ciblé complémentaire du 26 novembre — révisions et portée exactes

- 🟢 **2026-11-26 — code actif et provenance contrôlés :** moteur `7cd38100a0f480af093c076d1157c10467394927`, gitlink/vendor `240550925b0ef097c24c3035c063bdceadd872de`. Propriétaires C++ sélectionnés : `graphics_supervisor.cpp` (blob `634f7a6f...`), `native_image_layout.h` (blob `2bacc8eb...`) et `graphics_supervisor_protocol.h` (blob `f318dfdf...`). Ce contrôle **n'est pas une qualification console**.
- 🟢 **2026-11-26 — commandes comparées à Lichii `0288882f` et EglantinePS5 `75a552ff` :** VI2 31/32 acquiert puis duplique l'évènement natif (COPY handle), 261 l'attache au VSync ; GSV 435/111/423/429/315 prépare allocation, backing GPU, images et pool. Le décodage VI2 32 dans Encore exige `packet[0]=0x30`, `packet[1]=0x80000001`, `packet[2]=2`, puis le handle et l'index ; les upstream déduisent l'index depuis le descripteur TIPC. **Cette différence de validation n'est pas démontrée fautive dans les traces**.
- 🟢 **2026-11-26 — divergence de formats vérifiée dans le C++ actif :** le calcul GSV admet RGBA8 (1), RGB10A2 (4) et RGBA16F (5), tandis que `IVi2Session::Present` conditionne l'attachement à `preference[6] == 1` et construit le `NvGraphicBuffer` en `PixelFormat::Rgba8888`. C'est une limitation réelle du chemin de présentation ; **aucune preuve que MKW atteigne VI2 229 ni demande 4/5 dans ce log**, donc **aucun élargissement de formats hasardeux**.
- **Console non revalidée :** le log MKW cité plus bas provient du moteur `68122b0b`, antérieur au HEAD indiqué ici. Erreur VI `2114-0010` et zéro soumission/frame GPU sur ce test seulement. Les changements postérieurs ne prouvent aucune progression console.
- **CI du HEAD `7cd38100` : non verte.** Garde de provenance backports (`Backport tree drift`, arbre `6aa75174...`) et contrôle GPU dirty-memory (`gpu_dirty_memory_manager.h` blob effectif `7769e314...`) encore en échec. Ces gardes ne doivent pas être contournées sans requalification des sources concernées. Build PS5 toujours gelé ; aucune modification runtime ou merge dans ce contrôle.


## 2026-11-26 — P0 MKW : erreur VI 2114-0010 après préparation des images

🟢 **26/11/2026 — contrôle croisé de la trace PS5, du décodage Result, des trois propriétaires HLE et du comparatif NS2.** Pastille limitée à la provenance/lecture **source et logs**, **pas** à un correctif validé PS5.

**Preuve console exacte :** `crash-20261126-170642-stderr.log`, dernière campagne **moteur 68122b0bf143dd0a73562796f48cfdee179f9576** (binaire antérieur au gitlink actuel). MKW `0400C3F00006E000` :
- VI2 `212 → 251 → 31 → 261 → 32` ; GSV `434`, GPU Worker `101/211` réponses zéro, puis `1510` à répétition ;
- trois groupes `GSV 435 → 111 → 423 → 429 → 315` ; immédiatement ensuite ligne **`EDEN_APP_TERMINATE_RESULT title=0400C3F00006E000 raw=0x00001472 module=114 description=10`** ;
- dernier HLE échantillonné `IApplicationFunctions cmd22` = `SetTerminateResult` ; `guest_frame_handoff=0`, `gpu_submit_sample=0` à 10 et 30 secondes. **Le titre a effectivement signalé un échec VI avant toute soumission GPU invitée observée.** Les `loading_presents` appartiennent au lanceur et ne sont pas des frames invitées.

`0x1472 = (10 << 9) | 114`, soit **2114-0010**, module **114 = VI** : [SwitchBrew, Error codes](https://www.switchbrew.org/wiki/Error_codes). Le sens précis de la **description 10** n'est pas documenté dans les résultats publics contrôlés (1, 6, 7 seulement) : **ne pas l'inventer**.

**Propriétaires comparés** :
- Encore vendor actuel `encore-active/ns2-runtime/graphics_supervisor/core/hle/service/am/service/graphics_supervisor.cpp` blob `634f7a6fc5d27e13b39360c2d28ec961c4f36236`, `encore-active/ns2-runtime/hle/core/hle/service/am/service/native_image_layout.h` blob `2bacc8ebdc1c09cd96a7c83d26f57035619f622c`. `IApplicationFunctions::SetTerminateResult` actif `encore-active/ns2-runtime/am/core/hle/service/am/service/application_functions.cpp`, blob `9bfaa26664361994902d5b7f73d6a41ff0eadb07`.
- Lichii `src/core/hle/service/nx2_gsv.h` blob `7321dfd01092ac717db0b1a289119ce17db1ae9d` ; `src/core/hle/service/nx2_image_layout.h` blob `4160aeb42306ee058c6100e018ae220c220e5361`.
- EglantinePS5 `Eglantine/src/core/hle/service/nx2_gsv.h` blob `15c425ab929059119915a4e615bba55fb8f05ca6`.
- **VI2 31/32/261** : Lichii/Eglantine créent un événement de slot, le doublent avec le handle copié et l'abonnent au vsync 60 Hz ; Encore crée aussi un événement stable et un timer, avec décodeur strict `DecodeVi2NativeEventSlot`. La présence des commandes dans le log ne prouve toutefois pas le succès de chacune.
- **GSV 423/429/315** : Lichii/Eglantine se limitent à des registres d'images/mémoire plus permissifs ; Encore exige un backing NVMap réel, les permissions GMMU, des références parent/enfant, un groupement d'images valide et vérifie les réponses. Leur succès upstream **ne permet pas** de remplacer par des succès fictifs.

**Candidat causal P0, non résolu** : identifier laquelle des réponses VI2 ou GSV entre `31/32/261` et `435/423/429/315` déclenche la conversion en `VI:10`. Les anciennes traces indiquent uniquement les appels et le résultat final, **pas les paramètres ni résultats individuels des quatre HLE**. Le dernier patch `vendor 240550925b0ef097c24c3035c063bdceadd872de` rend `435/429` compatibles avec le format FP16 et `count=0` ; **aucune campagne console n'a vérifié s'il fait disparaître 2114-0010**. Ne pas attribuer ce résultat au GPU shader/compute, ni desserrer sans preuve les invariants NVMap/alias mémoire.

**Statut : P0 ouvert.** Contrôle source et décodage résultat : 🟢 2026-11-26 ; CI vendor de la correction GSV : verte ; build PS5 : **non lancé** ; gameplay MKW : **non validé**.

---

# 6. R-04 — KProcess / KThread / SVC / scheduling

## 6.1 `KThread::FinishTermination`

| Dépôt | Fichier / blob |
|---|---|
| Encore | `encore-active/eden-threading/src/core/hle/kernel/k_thread.cpp` — `d9cdbc92c12e1d1c67a5267cb5fa77f4f042ec18` |
| Lichii | `src/core/hle/kernel/k_thread.cpp` — `d6c12e150aa977d7f81f502bb3b70687743d8fb7` |
| Eglantine | `Eglantine/src/core/hle/kernel/k_thread.cpp` — `6d2d3380508a308df49ce9f4548fefc636e90690` |

Les trois :
1. vérifient que le thread n'est plus en exécution ;
2. signalent l'objet sous scheduler lock ;
3. notifient les waiters ;
4. exécutent le dernier `Close` **hors scheduler lock**.

Lichii a un commentaire plus détaillé sur les light locks processus ; Encore/Eglantine expriment la même contrainte sous une forme plus courte.

**Verdict : PARITÉ de contrat.**

## 6.2 `KScheduler::SwitchThread`

Blobs :
- Encore `6bf49c0165ecac602628679adbb8cee8d8407190`;
- Lichii `e008823a96dd04ee95cae93cd433529d2206bdf1`;
- Eglantine `8ee1d6f53e1316ae420281037332768dc838492e`.

Le changement de thread, l'accounting CPU, le previous-thread et le TLS suivent la même logique. Lichii/Eglantine ajoutent `Nx2ThreadStats::OnSwitch` pour l'observabilité.

**Verdict : PARITÉ runtime principale ; instrumentation upstream supplémentaire.**

## 6.3 `WaitSynchronization`

Blobs :
- Encore `15937d31e8cf9aa531f0fb95bf0ca991d239c85c`;
- Lichii `fe1b28a3adb9fabf777342ce2d11e53b581a1071`;
- Eglantine `2b019c52d1ed8a62f1d7b4b823b6294cadb40059`.

Les trois :
- valident le nombre de handles ;
- traduisent les handles en objets de synchronisation ;
- ferment les références au retour ;
- appellent `KSynchronizationObject::Wait`;
- convertissent `ResultSessionClosed` en succès comme prévu par ce chemin.

Différence :
- Lichii/Eglantine additionnent les ticks avec des additions simples ;
- Encore détecte les overflows et **sature au maximum signé**.

**Verdict : HARDENING ENCORE.**

## 6.4 Conclusion R-04

🟢 **2026-11-26 — R-04 contrôlé.**

Aucune divergence générale de scheduling ne justifie une correction aveugle. R-04 ne redevient P0 que si le log montre un thread guest, un SVC wait, un timeout ou un teardown précisément bloqué.

---

# 7. R-05 — Video decode pools 991 / 911 / 912

C'est le **plus gros écart ABI chiffrable** trouvé dans cette passe.

## 7.1 Propriétaires

Encore :
- `encore-active/ns2-runtime/graphics_supervisor/core/hle/service/am/service/graphics_supervisor.cpp`;
- helper `encore-active/ns2-runtime/hle/core/hle/service/am/service/native_image_layout.h` — blob `84217f9b62f64e9a48305c29cae7f320f5332d19`.

Lichii :
- `src/core/hle/service/nx2_gsv.h` — blob de la révision contrôlée `7321dfd01092ac717db0b1a289119ce17db1ae9d`.

Eglantine :
- `Eglantine/src/core/hle/service/nx2_gsv.h` — `15c425ab929059119915a4e615bba55fb8f05ca6`.

## 7.2 Table des commandes

| Cmd | Encore | Lichii/Eglantine |
|---:|---|---|
| 991 | `CalculateDecoderImagePoolBuffer` | calcul du layout decoder |
| 911 | `CreateVideoImagePool` | `CreateDecoderImage` |
| 912 | `DestroyVideoImagePool` | `DestroyNativeImage` pour le decoder |
| 961 | chaîne descriptor/query associée | `GetCpuUserImageDescriptor` et helpers associés |

🟢 **2026-11-26 — commandes 991/911/912 et helper de layout contrôlés.**

## 7.3 Layout 991 : formules différentes

### Encore

Pour NV12 :
- codes 1/4 ;
- dimensions paires requises ;
- pitch aligné à **256 octets** ;
- hauteur luma/chroma arrondie sur un petit multiple de lignes ;
- taille minimale et contrôles overflow ;
- total calculé à partir du nombre d'images.

Pour RGBA/BGRA :
- pitch aligné par pixels ;
- hauteur alignée à 128 ;
- stride d'image aligné à 8192.

### Lichii / Eglantine

Pour le layout decoder :
- NV12 codes 1/4 ;
- BGRA codes 2/5 ;
- autres codes courants → RGBA ;
- pitch aligné à **64 octets** ;
- plans alignés sur **128 lignes** ;
- le chroma NV12 commence après le plan luma aligné 128 lignes.

## 7.4 Exemple reproductible : NV12 1920×1080, count=1

| Valeur | Encore | Lichii/Eglantine |
|---|---:|---:|
| pitch | `0x800` = 2048 | `0x780` = 1920 |
| chroma offset | `0x21C000` | `0x21C000` |
| taille totale | **`0x32A000` = 3 317 760** | **`0x348000` = 3 440 640** |

**DIVERGENCE ABI/LAYOUT CONFIRMÉE.**

Le même chroma offset dans cet exemple est une coïncidence des deux alignements ; la taille de la seconde plane et le pitch restent différents.

Cela ne permet pas encore d'affirmer que l'une des formules est fausse pour le firmware/titre testé : il faut l'oracle de la requête réelle ou la taille attendue par le client. Mais si un des quatre titres atteint 991/911 juste avant le blocage, cette divergence passe immédiatement en tête de la liste P0.

## 7.5 911 / 912 : durée de vie

Encore ajoute une politique nettement plus stricte :
- contexte GPU prêt ;
- validation ownership du process ;
- validation NVMap/GMMU/backing ;
- pin de l'allocation ;
- IDs bornés et ledger ;
- destruction refusée si un mapping/ownership incompatible subsiste.

Lichii/Eglantine ont un registre decoder/native-image plus direct et une convention d'IDs partagée avec leur chaîne vidéo.

**Verdict : stratégies de durée de vie différentes ; aucun faux succès ne doit être ajouté uniquement pour imiter l'upstream.**

## 7.6 Référence indépendante nxnative

🟢 **2026-11-26 — nxnative `35fea5c2` recontrôlé après changement de HEAD ; `dm/host/hle_codec_video.c` reste exactement le blob `9b57466fd2a029c856c77d9a9cff7ced3aa1b28c`.**

`dm/host/hle_codec_video.c` blob `9b57466fd2a029c856c77d9a9cff7ced3aa1b28c` documente, à partir d'un SDK NS2 observé, la séquence :

**MakeDecodeImagePreference → CalculateDecoderImagePoolBuffer → InitializeDecoderImagePool → RegisterDecoderBuffer → Acquire/Release + sync handle.**

Il documente également un chemin CPU de lecture des images de decoder utilisé par un scénario de **Donkey Kong Bananza** plus tard dans le jeu.

Cette référence :
- **confirme la nature et la durée de vie du protocole** ;
- ne fournit pas à elle seule la preuve que le pitch Encore ou Lichii est le bon pour notre requête actuelle ;
- ne prouve pas que le freeze de boot actuel de DK est déjà dans cette chaîne vidéo.

## 7.7 Conclusion R-05

🟢 **2026-11-26 — R-05 contrôlé.**

**Candidat P0 très fort si le prochain log contient 991/911/912.**
Le premier contrôle doit alors enregistrer les 16 mots de préférence, width/height/code/count et comparer la réponse calculée au comportement attendu du client.

---

# 8. R-06 — Audio NS2

La comparaison montre qu'il ne faut pas classer l'audio « P2 par principe ». Il reste non prioritaire **tant qu'aucun log ne l'implique**, mais contient une divergence capable de bloquer un thread de titre.

## 8.1 Propriétaire final et headers

Encore PS5 final :
- TU : `headless/r23_audren_debug_ps5.cpp` — blob `0fff4af935ad9b1b8afa34c953e70a16fb0310ad`;
- interface NS2 : `vendor/encore-active/ns2-runtime/audio/core/hle/service/audio/nx2_audio_user_client.h` — blob `18b5c47cc85fe803fe7540c1824bd49c59bf853d`.

Lichii :
- `src/core/hle/service/audio/audio.cpp` — `9d9e1e6093bf55bd686f42290575093299a79b7f`;
- `nx2_audio_user_client.h` — `cde05e5576315b87d06ade179bce3f56dcb3825d`.

Eglantine :
- `Eglantine/src/core/hle/service/audio/audio.cpp` — `b4c6b69c11bb5c48f4bd64c12d1e6243317525e4`;
- `nx2_audio_user_client.h` — **même blob que Lichii `cde05e...`**.

## 8.2 `aud:u` : commandes désormais implémentées sur le propriétaire actif

🟢 **26/11/2026 — contrôle source exact** du vendor `0506a211d82c880a49053c2ecb1b3129523dcbb0` (header `encore-active/ns2-runtime/audio/core/hle/service/audio/nx2_audio_user_client.h`, blob `c1609a9c9c28bafdcbbd647ea964c3da2e9a28ee`), moteur `1a743355a025938def223e5f669d493192698fdb` qui épingle ce vendor ; comparaison Lichii `src/core/hle/service/audio/nx2_audio_user_client.h` (blob `cde05e5576315b87d06ade179bce3f56dcb3825d`). **Cette pastille valide le contrat C++ contrôlé, pas la CI, pas le build PS5 et pas le gameplay.**

| Cmd | Encore avant correctif | Encore actif | Lichii/Eglantine |
|---:|---|---|---|
| 0 | absent | `GetAudioInManager` → `audin:u` enregistré | `GetAudioInManager` |
| 1 | manager privé `IAudioOutManager` | instance `audout:u` enregistrée | instance partagée `audout:u` |
| 2 | manager privé `IAudioRendererManager` | instance `audren:u` enregistrée | instance partagée `audren:u` |

**La divergence de couverture de la commande 0 est corrigée côté source.** Le test hôte `tools/ns2/check_native_audio_virtual_device_host.py` exécute la classe extraite et compare l'identité des trois managers renvoyés, le second appel `aud:u 1` et le cas service absent. Son résultat CI doit être vérifié séparément.

## 8.3 Durée de vie audio : correction C++ publiée, qualification console ouverte

Lichii/Eglantine réutilisent les managers déjà enregistrés : créer un autre `AudioCore::AudioOut::Manager` peut capter ou perdre le callback de libération des buffers, puis immobiliser le thread audio avec des buffers non recyclés.

Encore appelait auparavant `rb.PushIpcInterface<IAudioOutManager>(ctx, system)` et construisait une nouvelle instance. Le vendor `0506a211` invoque désormais `system.ServiceManager().GetService<T>(service)`, puis `rb.PushIpcInterface<T>(ctx, manager)`. Si le service enregistré manque, il renvoie `ResultNotFound`, **sans inventer de propriétaire concurrent ni de succès**. Le TU final PS5 conserve `headless/r23_audren_debug_ps5.cpp` et inclut ce header partagé.

**Statut : correctif runtime intégré sur `main`, effet PS5 non testé.** La cause des freezes de MKW, Pokopia, DK, des autres titres NS2 et des saccades FC27 n'est pas établie par cette correction audio. Aucune mesure de performance ou première frame nouvelle.

## 8.4 Sysmix / services

Encore possède bien :
- `aud:u`;
- `auddmg:u`;
- `audsmx:u`;
- Sysmix partagé ;
- `stpl:u`;
- services audio NS1 standards.

Il n'y a donc pas d'absence générale du sous-système audio.

🟢 **26/11/2026 — contrôle source du propriétaire `stpl:u` HOS23/NS2.** Le CMake natif inclut l'implémentation NGC HOS23 et l'audio partagé NS2 ; tous deux enregistraient `stpl:u` quand le firmware de substitution annonçait 23.0. SM refuse la seconde inscription avec `ResultAlreadyRegistered`. Correction vendor [`d5f3a6df`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/d5f3a6df4f6a59846fc7a0dc0c03cadebb6e95f6) : en build PS5 unifié, l'audio reste l'unique propriétaire de `stpl:u` et son enfant conserve le handle mémoire HID NS2 (cmd 300) ainsi que les erreurs explicites des opérations SaveSlot NS1 452/454/455. Le profil NS1 seul maintient l'inscription NGC historique. Backport et sélection CMake cohérents ; **aucune validation build ou console PS5 à cette date.**

## 8.5 Référence nxnative

La recherche sur nxnative HEAD confirme qu'un SDK moderne peut ouvrir `aud:u` **dès le démarrage d'un thread audio** pour certaines notifications de sortie. Une absence de service y a déjà produit un abort dans un autre titre/SDK.

Cette référence justifie de ne pas ignorer `aud:u` lorsqu'il apparaît dans un boot log, mais ne prouve pas que DK/MKW/Pokopia/Z-A utilisent actuellement la même commande.

## 8.6 Conclusion R-06

🟢 **2026-11-26 — R-06 contrôlé.**

Statut recommandé :
- **P0 conditionnel aux logs**, pas P2 automatique ;
- aucun patch audio aveugle tant que la trace du titre ne montre pas le chemin.

---

# 9. R-07 — HLE secondaires : LM / NIFM / ACC / AM / SM

Cette zone est comparée au niveau des tables de commandes et des contrats NS2 qui diffèrent réellement. Les milliers de lignes de comportement standard ne sont pas transformées en audit général sans signature.

## 9.1 LM

Blobs :
- Encore `9136cf19b1176e96fb17609fd401e4592028d1e2`;
- Lichii `06767375f5edd29dfea0296649b6770e7faab5da`;
- Eglantine `a7d6d6e707a2ca0598929777003833735bb28733`.

Les trois exposent :
- 0 Log ;
- 1 SetDestination ;
- 2 TransmitHashedLog ;
- 3 DevNotify ;
- 11 Unknown11 ;
- puis les interfaces de contrôle/logger associées.

Encore a désormais un handler explicite pour `TransmitHashedLog` au lieu du slot nul historique.

**Verdict : PARITÉ de couverture utile.**

## 9.2 NIFM

Blobs :
- Encore `8933817310ed1d3988e9ff418390a8b3e7e71a41`;
- Lichii `16f4b4cd31897e3c1b77407d38f103cc4a9e85e4`;
- Eglantine `d481e4a4b5d34600e2e7c2a09243e259c2082773`.

Les tables de commandes visibles sont alignées pour les familles principales :
- Request 0..26 ;
- GeneralService incluant IP, profils, wireless/ethernet, scan, télémétrie, disponibilité, emulation/rewrite ;
- création GeneralService 4/5.

Les corps diffèrent sur les politiques réseau/host, mais **aucun ID manquant général n'est démontré par cette comparaison**.

**Verdict : tables alignées ; ouvrir uniquement la commande exacte d'un log.**

## 9.3 ACC

Blobs :
- Encore `bda184c54aa81a037f7ff064554fe9557fff47bb`;
- Lichii `aec08c4d3171a96d70f95b4fd12490a76f3540de`;
- Eglantine `772da97ef6df84709bb14122ba333a7a34e5c133`.

Les grandes tables account/network-service couvrent les mêmes familles standard aux IDs comparés. Lichii contient des fonctions supplémentaires liées à son environnement de compte/redirect qui ne doivent pas être importées comme prérequis de boot Encore.

**Verdict : pas de manque générique ACC démontré.**

## 9.4 SM

Blobs :
- Encore `2ef914e3f1b24442e1fa0130d5f8175111e7d316`;
- Lichii `64bb27bf078816f650f8b6ce440cccb8755d9175`;
- Eglantine `406d6c902865e98ff174031ad080160877ed06f0`.

Les commandes fondamentales sont alignées :
- Initialize ;
- GetService ;
- Register/UnregisterService ;
- DetachClient ;
- commandes Atmosphère 65000..65101.

Les différences sont surtout les politiques de services/stubs NS2.

**Verdict : aucune divergence de table P0 générale.**

## 9.5 AM — `IApplicationProxy`

### Tables

Encore :
- 40 → **`GetPerformanceFunctions`** ;
- 50/70/80/90 → interfaces NS2 ;
- 60 → `GetGraphicsScalingParametersFunctions`.

Lichii/Eglantine :
- 40 → interface générique NS2 stub ;
- 50/70/80/90 → interfaces NS2 ;
- 60 → `GetGraphicsScaleController`.

### Cmd 40

Encore fournit une vraie interface `IPerformanceFunctions` avec au moins :
- 0 IsCpuOverclockEnabled ;
- 1 SetCpuOverclockEnabled.

Lichii/Eglantine renvoient leur interface générique.

**DIVERGENCE CONFIRMÉE, mais Encore est ici plus spécifique.**
Ne pas la supprimer pour « ressembler » à l'upstream sans une requête incompatible observée.

### Cmd 60 / interface cmd 10

Le nom de classe diffère, mais le contrat a été vérifié :

Encore `graphics_scaling_parameters_functions.h` blob `bded1f902ac1a0995d71ffc3f425f33ba781b198`.

Lichii/Eglantine `graphics_scale_controller.h` : blob commun `61cb11df99c429fadc1415f0a460f8efcae0b5f8`.

Les trois :
- exposent cmd 10 ;
- renvoient **trois u32** ;
- valeur = `10, 0, 0`;
- exposent cmd 1050 pour l'activation de notification de changement.

**Verdict : PARITÉ ABI malgré le nom de classe différent.**

## 9.6 Conclusion R-07

🟢 **2026-11-26 — R-07 contrôlé sur les cinq familles demandées.**

Il n'y a pas de justification pour un nouvel audit HLE général. Les différences exploitables sont désormais localisées ; la suite se fait par **service + command ID du log**.

---

# 10. R-08 — FC27 : Maxwell shader / pipeline détaillé

Le but ici n'est pas de prétendre que toutes les saccades FC27 viennent des shaders, mais de comparer la chaîne réellement utilisée.

## 10.1 Propriétaires Vulkan comparés

| Dépôt | Pipeline cache | Blob |
|---|---|---|
| Encore | `encore-active/eden-vulkan/vk_pipeline_cache_cost.cpp` | `61450e8b8c5e76a59660649ed13941eb50e089cb` |
| Lichii | `src/video_core/renderer_vulkan/vk_pipeline_cache.cpp` | `6d05f1e86b22e4432c562bcff5c488e7583e5323` |
| Eglantine | `Eglantine/src/video_core/renderer_vulkan/vk_pipeline_cache.cpp` | `19356e9ef9a21b3ba902c11d2c2ae80d28f0ebd4` |

🟢 **2026-11-26 — slow path et création de graphics pipeline comparés.**

## 10.2 `CurrentGraphicsPipelineSlowPath`

### Encore

Encore :
- insère la clé à la première utilisation ;
- traduit le shader invité/SPIR-V au cold miss ;
- mesure explicitement les coûts PS5 ;
- conserve une politique de retry unique et retardé pour un pipeline ayant échoué ;
- borne les métadonnées de retry ;
- trace la première utilisation par hash lorsque l'observabilité est active.

### Eglantine

Eglantine possède :
- scheduled prebuild ;
- classification stutter trace ;
- récupération de pointeur d'une entrée évincée ;
- sauvegarde des pipelines utilisés ;
- `MarkUsed(frame_count)`.

### Lichii actuel

Lichii va plus loin :
- prebuild prêt / attente mesurée ;
- skip de certains mesh draws en attente ;
- récupération/rebuild depuis stages conservés ;
- suivi des évictions et retranslations ;
- sauvegarde et cycle de vie plus développés.

**DIVERGENCE ARCHITECTURALE CONFIRMÉE.**

Ce n'est pas un backport automatique : Encore a des contraintes PS5 et de snapshots guest spécifiques.

## 10.3 Traduction parallèle

Encore a une adaptation propre :
- snapshot immuable du TIC ;
- snapshot des CBUFs nécessaires ;
- pools privés par stage ;
- worker translation puis join contrôlé ;
- repli séquentiel si le snapshot n'est pas admissible ;
- la chaîne NS2 native reste séparée lorsque l'authentification/GMMU l'impose.

Lichii/Eglantine utilisent leur infrastructure `StageTranslation` / jobs shader plus générale.

**Verdict : stratégies différentes ; comparer les temps/hash, pas seulement le nombre de workers.**

## 10.4 Fragment shader « broken pattern »

Les trois arbres connaissent `HasBrokenPattern`.

Lichii/Eglantine au SHA comparé peuvent **sauter le pipeline** sur un driver non NVIDIA lorsqu'un motif connu est détecté.

Encore PS5 a explicitement modifié ce comportement dans le pipeline maintenu : au lieu de supprimer silencieusement le draw, il active un fallback SPIR-V ciblé pour les motifs concernés.

**Verdict : HARDENING fidélité Encore / divergence volontaire.**

## 10.5 Maxwell translator

La fonction `TranslateProgram` existe dans les trois chaînes et normalise les capacités hôte avant les passes.

Différence notable de génération actuelle :
- Lichii/Eglantine ont fait évoluer `MergeDualVertexPrograms` avec un `HostTranslateInfo` supplémentaire et utilisent leur infrastructure de translation parallèle ;
- Encore conserve son fork `eden-shader` et installe sélectivement des TU/headers maintenus via CMake afin de garder l'ABI cohérente avec le pipeline PS5 ;
- le moteur Encore sélectionne également un TU F2I R23 PS5 spécifique et un `vendor_workaround_pass.cpp` maintenu.

Cela confirme qu'un diff « copier tout `shader_recompiler/` depuis Lichii » serait dangereux : les interfaces et les propriétaires actifs ne sont plus identiques.

## 10.6 Ce qu'il faut pour relier cela à FC27

Pour passer de « divergence » à « cause P1 » il faut au moins :

| Preuve | Nécessaire |
|---|---|
| même scène FC27 | oui |
| mêmes SHAs moteur/vendor | oui |
| pipeline hash / shader hash | oui ou signature équivalente précise |
| cold/warm cache | oui |
| frametime associé | oui |
| résultat visuel/HUD associé si défaut d'image | oui |
| fonction de traduction/création identifiée | oui |

Sans cela, le différentiel shader reste une **carte de navigation**, pas une correction.

## 10.7 Conclusion R-08

🟢 **2026-11-26 — R-08 contrôlé au niveau architecture pipeline/cache/translation.**

Lichii actuel a davantage de mécanismes de prebuild/eviction/rebuild ; Encore possède en contrepartie des snapshots PS5, des fallbacks fidélité et des substitutions ABI spécifiques. Le prochain travail doit être **hash-ciblé**.

---

# 11. Matrice des divergences confirmées

Cette section sépare les différences réellement trouvées des simples zones ouvertes.

| Réf | Divergence confirmée | Niveau | Ce qui la rend causale |
|---|---|---|---|
| D-01 | C797/C7C0/C7B5 : upstream alias legacy, Encore conserve identité Ampere + registry native | architecture GPU | méthode/engine du log se bloque dans le chemin Encore |
| D-02 | Sémaphore Ampere : upstream continue sur acquire non satisfait, Encore parque/refuse la progression | synchronisation GPU | pending acquire observé + producer/release absent ou faux |
| D-03 | formats inconnus : Lichii/Eglantine ont `TryPixelFormat...` fail-closed pour blits ; Encore fallback générique hors garde NONE | fidélité/copie | format non nul inconnu effectivement utilisé par la ressource fautive |
| D-04 | GSV decoder layout 991 : pitch/alignements/taille différents | ABI vidéo | 991/911 atteint et client rejette/écrit selon autre layout |
| D-05 | `aud:u` cmd0 absent dans Encore | HLE audio | titre appelle cmd0 |
| D-06 | `aud:u` cmd1/2 : managers privés Encore vs managers enregistrés Lichii/Eglantine | durée de vie audio | buffers/session se bloquent après ouverture |
| D-07 | AM cmd40 : vraie interface performance Encore vs stub générique upstream | HLE AM | commande interne incompatible observée |
| D-08 | pipeline/cache Maxwell : politiques prebuild/eviction/rebuild différentes | performance P1 | hash/scène FC27 montre le stall dans ce chemin |
| D-09 | `SET_OBJECT class 0` : toléré/no-op d'unbind upstream, faute native Encore | GPU P0 conditionnel | log `cls=0000` / rejet SET_OBJECT juste avant le blocage |

Aucune ligne de cette table ne signifie « bug résolu » ni « bug démontré sur PS5 ».

---

# 12. Parités/hardenings confirmés — à ne pas re-auditer sans nouvel indice

| Réf | Contrat | Résultat |
|---|---|---|
| P-01 | Host1x CDMA dispatch principal | parité + bornage méthodes Encore |
| P-02 | Host1x Control teardown | stop token Encore supplémentaire |
| P-03 | NVDEC classique H264/VP8/VP9 | parité fonctionnelle principale |
| P-04 | KThread FinishTermination | parité : Close hors scheduler lock |
| P-05 | KScheduler SwitchThread | parité runtime ; stats upstream seulement |
| P-06 | WaitSynchronization | parité + overflow saturation Encore |
| P-07 | LM command table | parité utile |
| P-08 | NIFM command table principale | parité de couverture |
| P-09 | SM command table fondamentale | parité |
| P-10 | AM graphics scale cmd60→cmd10 | parité ABI `10,0,0` |
| P-11 | native tiling général software blitter Encore | présent ; pas un trou global |

Ces contrôles doivent éviter de refaire les mêmes études au prochain cycle.

---

# 13. Ordre de diagnostic dérivé de cette comparaison

Pour les quatre titres NS2 actuellement sans première frame stable, l'ordre n'est plus « auditer les huit zones » mais :

1. **Lire le dernier progrès réel dans le log.**
2. Si `C797/C7C0/C7B5` ou SEM_EXECUTE apparaît : ouvrir **R-02** à la méthode exacte.
3. Si `gsv 991/911/912` apparaît : ouvrir **R-05** immédiatement et comparer les 16 mots de préférence/layout.
4. Si `aud:u` apparaît : ouvrir **R-06**, surtout cmd 0/1/2 et ownership du manager.
5. Si un SVC wait domine : ouvrir **R-04** avec l'objet attendu, pas le scheduler en entier.
6. Si première frame mais image incorrecte : ouvrir **R-03** sur le format/copie exacte.
7. Si service HLE secondaire : ouvrir **R-07** uniquement avec service + cmd.
8. Pour FC27 : ouvrir **R-08** seulement avec pipeline/shader hash ou scène A/B.

---

# 14. Contrôles datés inscrits dans ce document

| Date | Zone | Contrôle réellement réalisé | Révisions |
|---|---|---|---|
| 🟢 2026-11-26 | BASE | HEAD moteur, gitlink vendor, vendor/main | moteur `64e1a743`, vendor `9de08e4f` |
| 🟢 2026-11-26 | CONTINUITÉ | HEAD moteur après commits concurrents + blobs sélecteurs inchangés | moteur `96ff6a6c`, vendor `9de08e4f` |
| 🟢 2026-11-26 | SOURCES | CMake/overlays GPU, Fermi2D, Vulkan, audio R23 | moteur `64e1a743` |
| 🟢 2026-11-26 | R-01 | CDMA, Control, NVDEC, VIC | vendor `9de08e4f`, Lichii `0288882f`, Eglantine `75a552ff` |
| 🟢 2026-11-26 | R-02 | bind C797/C7C0/C7B5, dispatch, sémaphores | mêmes SHAs |
| 🟢 2026-11-26 | R-03 | Fermi2D, software blitter, surface formats | mêmes SHAs |
| 🟢 2026-11-26 | R-04 | KThread, KScheduler, WaitSynchronization | mêmes SHAs |
| 🟢 2026-11-26 | R-05 | 991/911/912 + layout + nxnative codec protocol | + nxnative `35fea5c2` (oracle codec blob inchangé) |
| 🟢 2026-11-26 | R-06 | audio owner final, aud:u, managers + référence nxnative | mêmes SHAs |
| 🟢 2026-11-26 | R-07 | LM/NIFM/ACC/SM/AM tables + graphics scale ABI | mêmes SHAs |
| 🟢 2026-11-26 | R-08 | pipeline cache, slow path, translation Maxwell | mêmes SHAs |

**La pastille verte certifie le contrôle de source/contrat, pas une validation CI/build/console.**

---

# 15. État de validation

## A — Correctifs C++ runtime

**Aucun correctif C++ n'est introduit par ce document.**

Les divergences D-01 à D-08 sont maintenant suffisamment localisées pour guider un correctif ultérieur, mais aucune n'est corrigée « par ressemblance » sans trace causale.

## B — Tests / CI / build / console

- Aucun test hôte nouveau lancé pour cette passe documentaire.
- Aucun build natif PS5 déclenché.
- Aucune nouvelle installation console.
- Aucune première frame NS2 revendiquée.
- Aucun gain FC27 revendiqué.

## C — Anomalies réellement ouvertes après comparaison

Priorité conditionnelle la plus élevée :

1. **GSV 991/911 layout decoder** si ces commandes apparaissent dans les logs.
2. **Ampere semaphore / C797 / C7C0** si le dernier progrès GPU se situe là.
3. **SET_OBJECT class 0 / `cls=0000`** si le dernier bind natif est rejeté ; vérifier d'abord si le titre demandait réellement un unbind.
4. **`aud:u` cmd0 ou manager privé** si la chaîne audio intervient avant le blocage.
5. **format non nul inconnu en blit** si une ressource fautive le montre.
6. **pipeline/shader FC27** uniquement par hash/scène.

## D — Travail périphérique

La documentation seule ne vaut aucun progrès gameplay. Son utilité est de fermer les faux « trous généraux » et de réduire le prochain diagnostic à quelques divergences concrètes, vérifiables sur la trace PS5.

---

# 16. Règle de continuité

À chaque nouveau test console :

- inscrire Title ID + SHA moteur/vendor ;
- rattacher le dernier progrès à R-01..R-08 ou au comparatif principal ;
- ajouter 🟢 + date uniquement après contrôle réel du contrat ;
- si une divergence devient causale, documenter **symptôme → log → fonction → upstream → patch → tests → build → résultat console** ;
- ne jamais remplacer une attente GPU par un succès silencieux, un layout par une supposition ou un manager par un stub uniquement pour « passer plus loin ».

**Objectif final : première soumission GPU puis première frame invitée réelle pour NS2, et pour FC27 une cadence/fidélité mesurées — pas un score de complétude documentaire.**
---

## R-08 complément — lecture FC27 de la campagne PS5 26/11

### 🟢 2026-11-26 — Contrôle des mesures FC27 et des recommandations Vulkan/AMD/NVIDIA

Capture de référence **antérieure aux nouveaux correctifs** : `heap(20261126-163140).log`, moteur `68122b0bf143dd0a73562796f48cfdee179f9576`, NS1 FC27. **121 fenêtres de ~5 s, 16 937 images, moyenne pondérée 27,89 FPS, minimum fenêtre 14,093 FPS, pire image 508,771 ms, 41 images >100 ms (15 >200 ms, 2 >500 ms).** Attentes cumulées des mutex invités `31 309,8 ms`, 1 086 559 contentions ; ces cumuls couvrent les threads et **ne sont pas des temps par image**.

Comparaison des fenêtres : **24 fenêtres <25 FPS** → moyenne `cache_wait_ms=838` ms / 5 s et `cache_contended=27012` ; **80 fenêtres >=29,8 FPS** → `104,2` ms et `4329`. Le compteur de fences GPU est inférieur dans les fenêtres dégradées. Corrélation nette de contention CPU BufferCache/TextureCache, **cause exclusive non prouvée** ; `jit_ms=0` sur ces fenêtres ne prouve pas que le JIT n'intervient jamais.

Sources propriétaires croisées : [Khronos Vulkan — Profiling](https://docs.vulkan.org/guide/latest/profiling.html) (bulles CPU/GPU, waits) et [CPU/GPU sync](https://docs.vulkan.org/samples/latest/samples/performance/wait_idle/README.html) (éviter waits globaux, fences par tâche) ; [AMD GPUOpen — Vulkan Barriers](https://gpuopen.com/learn/vulkan-barriers-explained/) (dépendances assez précises pour ne pas drainer inutilement la GPU) ; [NVIDIA — Vulkan Do's and Don'ts](https://developer.nvidia.com/blog/vulkan-dos-donts/) (préparer le travail sans attendre chaque soumission, principe transposable, pas de réglage matériel NVIDIA sur PS5). Le cache shader déjà admis dans les logs (`compute_records=148`, `graphics_records=696`, ~10,35 Mio) et le pipeline builder déjà placé en FIFO/RR ne justifient **pas** une nouvelle précompilation arbitraire.

**Décision :** prioriser un raccourcissement des sections critiques des caches *dans les sources effectivement sélectionnées*, en conservant ordre de publication mémoire, cohérence des textures/HUD et protections CPU-write. Un microbench ou une CI verte ne prouve aucun gain de gameplay. Ne pas déclencher de build PS5 avant correction fonctionnelle et autorisation.

---

## Complément transversal NS2 — matrice multi-jeux nxnative / nxnative_patch (26/11/2026)

**Portée :** élargissement à la compatibilité NS2 sans exception de titre ; *pas* une déclaration « tous les jeux fonctionnent ». Références croisées : `seedds/nxnative main@2f959ede5f1e08f10fe214e2e61933a051bdd515`, `dukantic/nxnative_patch` (Gitea), Lichii `0288882f`, EglantinePS5 `75a552ff`. nxnative exécute du code ARM sur Apple Silicon avec Metal ; Encore émule les services/GPU sur PS5 Vulkan/RADV. Seuls les **contrats invités** peuvent être transposés après vérification, pas les optimisations ou résultats Mac comme qualification console PS5.

🟢 **2026-11-26 — périmètre source contrôlé** : index `dm/games/README.md` et notes des dix-neuf jeux NS2 du README nxnative (profils, versions, moteurs, SDK, graphismes) ; revue transversale de `docs/reference/services.md` (`61830ce2...`), `memory.md` (`20b55cbf...`), `rendering.md` (`8d8ea73a...`), `shaders.md` (`26f149fd...`). Pastille = sources consultées et contrats identifiés, **pas** compatibilité PS5 ni couverture exhaustive.

| Famille / titres révélateurs | Constat dans les références | Contrat Encore réellement vérifié / suite |
|---|---|---|
| **Caméra/fin de session — Star Fox, MKW, GameChat** | Star Fox SDK 21.4.4 attend caméra non branchée : session enfant cmd 3 succès, cmd 4 finalisation succès, cmd 21 COPY événement muet, cmd 29 `0x7c4` (absente). Le GSV parent appelle aussi `603 DestroyCameraContext`. | 🟢 **2026-11-26 — correctifs C++ actifs contrôlés** : vendor [`74673e41`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/74673e41e50a6c4dd70875b5f8b2945ebb13cb59) (cmd 4/29, préserve 3/21) puis [`acdd7607`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/acdd7607f3a3a19d9ccefbe4ab3764877cdc2be0) (GSV 603, décrémente uniquement après MOVE 602 réellement publié). Propriétaire : `encore-active/ns2-runtime/graphics_supervisor/core/hle/service/am/service/graphics_supervisor.cpp` et header associé. CI/test/PS5 de `acdd7607` **à confirmer** ; aucun gameplay revendiqué. |
| **NRR version 1 / NRO dynamique — Mario Tennis Fever** | NRR v1 (+5=1) décale les champs de **0x180** : offset hash à +0x4c0, count à +0x4c4 ; le jeu décode un NRO d'environ 24,7 Mo à l'exécution. | 🟢 **2026-11-26 — défaut C++ corrigé, PS5 non validée** : vendor [`8ae1a860`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/8ae1a8602afa7419f15cd355b871fb1d95760dcf) valide NRR v0/v1, décalages +0x340/+0x4c0, bornes du tableau, compte maximal 65536 (2 Mio), lectures invitées et allocation avant publication. L'overlay actif `eden-backports/src/core/hle/service/ro/ro.cpp` (SHA-256 `e5918467...`) et son manifeste sont associés au delta de production `eden-ns2-ro-nrr-v1.patch` ajouté à `tools/apply-eden-backports.sh`, sans modifier la source Eden d'origine. **CI replay / compilation / chargement NRO et gameplay PS5 restent à confirmer.** |
| **GPU time / cadence dynamique — Welcome Tour, Splatoon Raiders** | Le temps de *scheduling* GPU invité n'est pas le « busy time » ; certaines résolutions dynamiques l'utilisent. | 🟢 **2026-11-26 — ABI et C++ actifs contrôlés** : l'interface GSV 1121 fournit `GraphicsFrameSession` ; commande TIPC 11 (27 avec en-tête), entrées `u64 begin/end`, sortie `u64`. Vendor [`31f299fa`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/31f299fa700c584bf2a8feba55e34d2c4e62e0b0) valide forme/taille IPC et retourne `max(end-begin,0)` borné au `TimeSpan` signé, comme modèle de programmation d'une seule application invitée ; **ne mesure pas** le GPU Vulkan occupé. Témoin du décodeur C++ réel avec Clang C++20/UBSan **réussi** dans le [job vendor `45891710129`](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/45891710129). **Pas de frame ni de gameplay PS5 validés.** |
| **Graphismes avancés — Fast Fusion, PRAGMATA, Yoshi, Zelda OOT, MKW** | Shaders Ampere task/mesh, registres/banques, lectures de handles, rendu multicouches, barrières et alias textures. | Vérifier les opérations Ampere/NVN2 observées et leur interprétation **dans le C++ réellement compilé**, conserver ordre des writes/copies/fences et format ; les réussites Metal ne prouvent pas la parité RADV. |
| **Mémoire/loader — Bananza, Kirby Air Riders, Hyrule Warriors, Xenoblade, Pokopia** | Politiques VAMM distinctes suivant NPDM (`sys_resource` parfois nul), tailles de régions et pools >4 Go, NUP/upgrade à plusieurs programmes. | Vérifier région/ownership/admission NVDRV2, allocation GPU, NUP/ExeFS/RomFS multi-programmes et vrai `GPFIFO` titre par titre ; ne pas forcer un alias global ou une allocation factice. |
| **Service GameChat et virtual camera — Hyrule Warriors, Star Fox, Pokopia** | Initialisation chat et surfaces caméra, fenêtres virtuelles hors écran, Guest GameShare. | Continuer les contrats IPC exacts ; ne pas publier une fausse frame invitée ni compter une fenêtre caméra/launcher comme rendu jeu. |

**Mise à jour du 26/11 — provenance du nouveau contrat :** le correctif de calcul du temps GPU est un changement runtime ciblé du propriétaire NS2, pas une optimisation de FC27 ni une garantie de résolution dynamique. La réponse représente la durée pendant laquelle le seul processus invité peut être programmé, et ne déduit pas une durée de travail GPU à partir des fences. Le correctif a son contrôle hôte mais reste non qualifié sur PS5.

**🟢 2026-11-26 — VI2 107/301/354, contrat d'affichage contrôlé et implémenté.** Vendor [`5bb10262`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/5bb102629fa51c9198208e6139e27d57b05cb900), `graphics_supervisor.cpp` blob `e16a1101...` et `graphics_supervisor_protocol.h` blob `c15973e0...`. Le schéma [ScarletNX `gsv.swipc`](https://github.com/scarletnx/ScarletNX/blob/fc886c31d6245ac160f5ebf3791df1e28a3fcbe5/src/nx/hle/services/gsv.swipc) décrit 107 (nom u64 -> trois u64), 301 (nom, valeur, masque u64 -> Result), 354 (nom u64 -> bitset u64). Les trois étaient explicitement NotImplemented dans Encore. Nouveau comportement : identité et forme TIPC contrôlées, affichage VI ouvert exigé, capacités SDR/60 Hz uniquement, bits 120 Hz et VRR non annoncés, sélection bornée aux bits connus sans modification du mode effectif. La convention historique de 103 n'est pas modifiée ; le nouveau contrat 354 utilise le bit 0, pas la valeur numérique 60. Aucun changement de cadence, aucune fausse frame. Tests du décodeur de production dans le témoin vendor existant et adaptation du test moteur `tools/ns2/test_graphics_hle.cpp`. CI, compilation complète, console PS5 à confirmer. Le chemin 229 (formats autres que RGBA8 et allocations GraphicBuffer avant AttachBuffer) reste ouvert : ne pas modifier les layouts sans chaîne complète de consommation Vulkan.


**🟢 2026-11-26 — VI2 229, allocations hôtes précédant AttachBuffer contrôlées et corrigées.** Vendor [`52b65829`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/52b6582953b9b6c986f3fb9ebeea4b707cd50aab), propriétaire actif `graphics_supervisor.cpp` (sélection `headless/CMakeLists.txt` EDEN_NS2_SUPERVISOR_ROOT). Les deux blocs d'allocation hôte sont terminés avant construction de GraphicBuffer et acquisition de son duplicate/pin NVMap ; échec de l'une ou l'autre allocation -> ResultOutOfResource, sans appel AttachBuffer ni publication du slot. Le shared_ptr aliasant ne requiert aucune troisième allocation ; sa durée de vie conserve l'objet et son destructeur. Témoin existant `tools/ns2/check_native_vi2_oom_host.py` étendu aux deux échecs et à la rétention ; CI à confirmer. Les échecs internes de PinHandle et QueueBuffer après publication restent distincts et ouverts. Lichii/Eglantine utilisent le même contrat AttachBuffer ; aucune substitution de format : 4/5 dans PixelFormat Android signifient RGB565/BGRA8888, pas RGB10A2/RGBA16F. Le conflit 103 (ScarletNX bitset contre Lichii/Eglantine Hz + bool) reste ouvert, pas de changement d'ABI sur preuve contradictoire. Aucun gain console revendiqué.

\n**🟢 2026-11-26 — provenance du manifeste de livraison et gitlink contrôlée.** Moteur `66f998ca` avant cette mise à jour, vendor `52b6582953b9b6c986f3fb9ebeea4b707cd50aab` (arbre `d56f1f3e...`) : manifeste `da4e380e...`, toujours 84 entrées sources/recettes de build, 52 témoins SHA256 dont deux nouveaux RO/NRR et STPL. La vérification de ces deux noms et empreintes ne change ni le runtime ni les données GPU. La Fast Gate reste à requalifier sur le commit qui actualise son registre ; aucun build console ni première frame démontrés.\n
**Échantillon de titres NS2 nxnative parcouru :** Donkey Kong Bananza, Fast Fusion, Fire Emblem Fortune's Weave, Hyrule Warriors: Age of Imprisonment, Kirby Air Riders, Mario Kart World, Mario Tennis Fever, Welcome Tour, Nintendo Switch Sports Resort, Orbitals, Pokémon Pokopia, PRAGMATA, Splatoon Raiders, Star Fox, Wonder NS2 Edition, Zelda Ocarina of Time NS2, Xenoblade Chronicles 2 et X NS2, Yoshi and the Mysterious Book. Le gameplay Mac annoncé dépend de la version, du matériel et du profil de chaque jeu ; aucune ligne ne signifie « support PS5 acquis ».

**Couple épinglé lors du contrôle VI2 107/301/354 :** moteur `cd7ec379`, vendor `5bb102629fa51c9198208e6139e27d57b05cb900`, `encore-overrides` inchangé. **Pas de build natif, pas de test console, pas de merge.** MKW `2114-0010`, premier `GPFIFO` et première frame invitée, autres démarrages NS2 et FC27 restent ouverts. Aucune jauge de complétude n'est assimilable à une qualification console.


---

## Contrôle pré-console du 27/11/2026 — couple FC27/NS2 candidat

🟢 **2026-11-27 — contrôle source/contrat, pas validation console.** Couple contrôlé avant cette mise à jour documentaire : moteur `016841d49fa6da400fe1db0600c3820dadb5e2c4`, vendor/gitlink `57be62ed6bcc872a850676f92f55de92ace7a290`, `encore-overrides` `cfb46f7307e3d1f1c4daa70acaf540cfed78082a`. Le vendor final est un successeur de `806252e96253489c18d11551bf2dcfd668502719` (dernier test PS5 du 26/11) avec **26 commits** et conserve les propriétaires NS2 déjà sélectionnés ; les deux derniers changements runtime sont `60ff8dcaac` (fast-guards BufferCache) et `57be62ed6b` (UsageTracker idempotent entre resets).

**NS2 — couverture post-test contrôlée :** MKW conserve les correctifs VI2/GSV (image groups consécutifs, producer/layer transactionnel, disponibilité/rebind, format FP16/count, capacités 107/301/354 et allocation 229) ; Pokopia conserve le retirement strict des sémaphores/timestamps, le désappairage `SET_OBJECT(0)`, et le chemin GPFIFO déjà qualifié ; DK/Z-A conservent NRR v1/NRO, correctif JIT prelude, ownership StreamPlay/audio et le teardown GPU annulable. Le blocage de fermeture observé sur Pokopia a été localisé dans `gpu_core->NotifyShutdown()` / `gpu_thread.Stop()`; le runtime actuel annule les waits de fence pendant shutdown et découple le callback inter-list de la durée de vie du `DmaPusher` (`80468e0d` puis `8d3eaa48`). **Aucune de ces lignes ne prouve une première frame PS5.**

**FC27 — cause mesurée et correctifs actuels :** la capture `heap(20261126-163140).log` montre 121 fenêtres ; les 24 fenêtres <25 FPS ont environ **836 ms/5 s** d'attente BufferCache contre **104 ms/5 s** pour les 80 fenêtres >=29,8 FPS, avec corrélation FPS ↔ attente BufferCache d'environ **-0,807**. TextureCache est marginal sur cette mesure. Le vendor `60ff8dcaac` évite les mises à jour/bindings de stages vides ou inchangés sous la section critique ; `57be62ed6b` évite de retraverser les mêmes pages UsageTracker avant Reset tout en réarmant le cache après Reset. Pas de write-behind, pas de faux fence, pas de modification de contenu buffer/texture.

**Inconnues qui exigent la prochaine console :** premier GPFIFO et première frame réels par titre NS2 ; résultat précis des commandes GSV/VI2 si MKW bloque encore ; producteur d'un éventuel `pending_native_acquire` Pokopia ; boot réel DK/Z-A ; pour FC27 p50/p95/p99, pauses >100 ms, HUD/textures, latence pause, cadence et crash de fermeture dans la même scène/cache. Les divergences D-03/D-04/D-07 restent conditionnelles à une signature de log absente ; D-02 reste volontairement strict. **Compatibilité exhaustive NS2 non revendiquée.**

**Réconciliation de la matrice D :** D-05/D-06 (`aud:u`) et D-09 (`SET_OBJECT class 0`) sont désormais traités dans le runtime sélectionné ; D-08 a reçu le lot BufferCache ciblé ci-dessus. D-01 reste une différence d'architecture Ampere, D-02 un choix de synchronisation sûr, D-03/D-04/D-07 restent à ouvrir uniquement si une trace réelle les désigne. Aucun nouveau patch n'est justifié par le comparatif seul avant la prochaine campagne PS5.


---

## Contrôle post-console du 27/11/2026 — réconciliation R-02 / VI2 sans exception de titre

🟢 **2026-11-27 — contrat source contrôlé.** La règle de ce document « compatibilité NS2 sans exception de titre » est désormais appliquée au chemin `PresentClientBuffer` du vendor `9d8b9c280a9907a9881abcc974a1fde248d73fec`. L'ancien branchement spécifique Donkey Kong Bananza a été retiré. La synchronisation décide entre fence courante et fence précédente à partir de l'état du producteur : progression du syncpoint, canaux natifs suspendus derrière une acquire et capacité du CPU invité à publier la release attendue.

Ce comportement est la traduction directe de **R-02** : identifier le producteur d'une attente de sémaphore au lieu de la neutraliser. Le registre natif suit les releases GPU et leur époque ; `DmaPusher` distingue une acquire résolue par producteur GPU d'une dépendance CPU/indéterminée ; `Scheduler::HasCpuBlockedNativeChannels()` expose seulement les canaux effectivement parqués. Il n'existe pas de sélection par `ProgramId` dans cette politique. Les gardes source `de047ccb` / `42a10d25` empêchent le retour d'une exception Bananza/Ocarina dans ce chemin.

🟢 **2026-11-27 — séparation testée / non testée contrôlée.** La campagne console de référence utilisait moteur `e9a910cc2eb527859905484dfdcb1dfd87daa5b9` + vendor `57be62ed6bcc872a850676f92f55de92ace7a290`. Elle ne contient donc ni la généralisation de Present, ni `334915ab` (GSV mode 0), ni la série de handoff premier SVC, ni le correctif NUP `c42ef6a`. Le résultat Bananza figé, le `PC=0x4` MKW et les chargements infinis ne peuvent pas être utilisés pour invalider ou valider ces successors.

**Statut :** source/contrat et QA hôte contrôlés ; build PS5 et console du nouveau couple non validés au moment de cette note. Aucun titre n'est déclaré jouable sur cette base documentaire.


---

## Recontrôle post-console du 01/12/2026 — lot 01, ouvert (aucun build)

**Le bilan du 27/11 ne constitue plus une qualification de la livraison.** Console : moteur `a1001033be80fceaa013a26e38369acbadd46007`, gitlink vendor et HEAD vendor `1ca19871569205db18e1e1424ce98f680e30f44d`, overrides `cfb46f7307e3d1f1c4daa70acaf540cfed78082a`. Journaux privés du 01/12 (collecte 18:36), 0/5 jeux jouables, 0 complétion GPU enregistrée. DKB : deux admissions GPFIFO natives (3/4 entrées, flags 0x104), trois classes liées, boucle syncpt 201/202, arrêt watchdog ; MKW/Pokopia : PC=0x4, LR distincts ; Z-A et FC27 : chargement bloqué. Pas de nouveau test console demandé.

Upstream relu : Lichii `nx2@30f4b72fdaab04f070c483b65262ae9c6ed2e745`, EglantinePS5 `main@75a552ff945521eb31adf34f34ccb73a003809dc`. Référence FC27 jouable 26/11 : moteur `68122b0bf143dd0a73562796f48cfdee179f9576`, vendor `806252e96253489c18d11551bf2dcfd668502719` (16 937 images, 27,89 FPS, pas une référence NS2 jouable). Les comparaisons GitHub 26/11→01/12 retournent 1743 commits moteur et 1299 vendor, avec 300 fichiers affichés chacun : listes potentiellement plafonnées, pas un inventaire exhaustif. Ne pas traiter les anciens chemins supprimés comme des pertes sans vérifier leur propriétaire migré.

**Méthode :** extraction des corps complets depuis les sources aux SHAs indiqués ; alignement LCS (plus longue sous-séquence de lignes après trim), blancs/commentaires inclus. Une valeur N/M indique N lignes alignées sur M lignes du corps Encore, pas une mesure d'équivalence sémantique. Les plages upstream permettent de relire chaque divergence. Les fichiers ci-dessous sont sous `encore-active/eden/src/` ; CMake moteur L2546–2606 (worker/DMA/G21), L2673–2735 (Host1x), L4019–4082 (NVDRV/scheduler), L4198–4230 (GSV), L5247–5255 (unicité des propriétaires). Le rasterizer maintenu est `renderer_vulkan/vulkan_rasterizer.cpp` (CMake L1414–1423, vulkan.cmake L1209–1215), **pas** le `vk_rasterizer.cpp` écarté de la liste de sources. Le worker natif est `video_core/gpu_thread.cpp`, pas l'ancien `gpu_thread_quiet.cpp`. Graphe Ninja et ELF non reconstruits pendant ce lot.

### Suivi des huit zones — complément du lot 01

| Zone | Contrôle du 01/12 | Statut |
|---|---|---|
| R-01 Host1x | Control::ProcessMethod : Encore `video_core/host1x/control.cpp` L13–27 (15 lignes), Lichii même chemin L12–26 (13 alignées), Eglantine L13–26 (12 alignées). Encore transmet le stop_token à Execute ; cela ne prouve pas que toutes les attentes d'arrêt sont annulables. | Partiel : CDMA/NVDEC/VIC et Execute restent à relire. |
| R-02 Ampere | DKB lie réellement C797/C7C0/C7B5 après la première admission ; le lot principal recontrôle GPFIFO, Scheduler et DispatchCalls. Aucun compteur de retirement atteint. | Partiel : CallNative3D/Compute/DMA et sémaphores par méthode non requalifiés. |
| R-03 formats/tiling | Aucun signal d'un format fautif dans les extraits considérés ; l'absence de signal n'est pas une preuve de parité. | Non recontrôlé. |
| R-04 KThread/SVC | KThread::FinishTermination : Encore `core/hle/kernel/k_thread.cpp` L435–454 (20), Lichii L435–457 (19 alignées), Eglantine L437–456 (20 alignées). Corps proche, mais ne couvre ni IPC, ni restauration de contexte, ni ordonnanceur. | Partiel : PC=0x4 toujours ouvert, instruction avant LR manquante. |
| R-05 vidéo | Aucun nouveau contrôle du contrat 991/911/912 dans ce lot. | Non recontrôlé. |
| R-06 audio | Aucun nouveau contrôle audio dans ce lot. | Non recontrôlé. |
| R-07 services secondaires | Le diagnostic PC=0x4 ne désigne pas encore un service précis. | Non recontrôlé. |
| R-08 FC27 | GetFlushArea, ReleaseFences, WaitForIdle, NotifyShutdown et Stop sont textuellement identiques (après trim) à la référence jouable 26/11 ; cf. lot 01 du comparatif principal. | Partiel : regression pre-GPU ouverte ; shader/pipeline/BufferCache non requalifiés. |

### Périmètre et suite de qualification

Les deux comparatifs doivent conserver les extraits et statuts historiques, et ajouter des lots datés sur les propriétaires actuels, pas réécrire la photographie du 26/11. Ce lot comporte 2 homologues R-01/R-04 alignés ligne par ligne et 14 dans le document principal ; les 8 zones ne sont pas déclarées clôturées. Aucune correction C++, aucun build ni test console demandé. Le prochain lot doit privilégier R-02/P0-SY, R-04/P0-K et le diff FC27 pré-GPU, puis compléter toutes les autres lignes avant toute déclaration de couverture.

Lien : [lot 01 du comparatif principal](./EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md#recontrôle-post-console-du-01122026--lot-01-ouvert-aucun-build).


---

## Recontrôle post-console du 01/12/2026 — lot 02, ouvert (aucun build)

Moteur de travail `0ce7f95525cac926dca0b2b87ff85774c4292cf7` (lot 01 documentaire uniquement), binaire testé `a1001033be80fceaa013a26e38369acbadd46007`, gitlink/HEAD vendor `1ca19871569205db18e1e1424ce98f680e30f44d`, overrides `cfb46f7307e3d1f1c4daa70acaf540cfed78082a`. Upstream inchangés depuis lot 01 : Lichii `30f4b72fdaab04f070c483b65262ae9c6ed2e745`, EglantinePS5 `75a552ff945521eb31adf34f34ccb73a003809dc`. Aucun nouveau résultat console. Les sources sont lues à ces révisions, pas depuis un nom de branche flottant.

Méthode identique au lot 01 : corps complets, LCS après trim (commentaires et blancs inclus). Les colonnes Lichii/Eglantine indiquent plage et nombre de lignes alignées, pas équivalence fonctionnelle. Les chemins Encore sont relatifs à `encore-active/eden/src/`, les chemins homologues Lichii à `src/`, Eglantine à `Eglantine/src/`, sauf précision. Vérification statique des sélecteurs du moteur : CMake L2091–2101 (NVMap), L2167–2176 (page-table), L2585–2593/4040–4046 (DMA/Puller), L3844–3870 (heap/SVC commun), L4005–4016 (AS), L4198–4230 (GSV), L5184–5216 (NX), L763–772 (BufferQueue). Le bridge CPU6 copie exclusivement trois propriétaires statiques (global_scheduler_context, A32, A64), il ne réécrit pas KScheduler::SwitchThread. Pas de nouveau graphe Ninja ou ELF natif.

### R-01 / R-02 / R-04 : fonctions supplémentaires alignées

| Zone / fonction | Encore — plage (longueur) | Lichii — plage, alignées | Eglantine — plage, alignées | Observation |
|---|---|---|---|---|
| R-01 CDmaPusher::ExecuteCommand | video_core/cdma_pusher.cpp 116–149 (34) | 116–142, 25 | 97–123, 26 | Garde NUM_REGS, stop_token du thread. Lichii actuel a lui aussi ajouté un stop_token : ancienne affirmation « upstream non annulable » à nuancer. |
| R-01 Control::Execute | video_core/host1x/control.cpp 29–32 (4) | 28–33, 2 | 28–31, 2 | Encore et Lichii propagent l'annulation jusqu'à WaitHost ; Eglantine non. |
| R-01 Nvdec::Execute | video_core/host1x/nvdec.cpp 78–94 (17) | 69–85, 17 | 69–85, 17 | Corps identique aux deux ; NVDEC classique seulement. |
| R-01 Vic::Execute | video_core/host1x/vic.cpp 175–289 (115) | 105–185, 57 | 112–170, 55 | Gardes et conversion différentes, pas de signature VIC dans les éléments retenus. |
| R-02 ProcessBindMethod | video_core/engines/puller.cpp 160–334 (175) | 355–408, 34 | 328–381, 34 | Identité Ampere conservée ; unbind 0 présent L271–288, ne pas retirer. |
| R-02 CallEngineMethod | puller.cpp 1728–1781 (54) | 747–777, 27 | 717–747, 27 | Dispatch natif distinct C797/C7C0/C7B5, authentification ; ne pas recopier alias legacy. |
| R-04 KScheduler::SwitchThread | core/hle/kernel/k_scheduler.cpp 332–388 (57) | 326–385, 57 | 327–386, 57 | Toutes les lignes Encore alignées, 3 lignes supplémentaires dans chaque fork ; pas de preuve concernant LoadContext/SaveContext. |
| R-04 WaitSynchronization | core/hle/kernel/svc/svc_synchronization.cpp 56–105 (50) | 55–101, 42 | 56–102, 42 | Validation handles, wait et conversion SessionClosed conservées ; timeout saturé en cas d'overflow. |

**Extensions R-02 lues en plus :** `CallNative3D` puller.cpp L926–1093 (168 lignes) ; `CallNativeCompute` L1097–1238 (142 lignes). Pas d'homologues directs : upstream route par le moteur legacy, Encore implémente MME/QMD/PCAS et refuse une séquence incohérente. Les méthodes QMD 0xae/0xaf/0xb0, report semaphore 0x6c3 et inline 0x107 sont visibles L1228–1234. DKB atteint les binds, pas la dernière méthode précise. Comparer les contrats d'une méthode exécutée avant toute substitution du lowering. Les trois extensions de sémaphore sont relues dans le document principal ; les deux upstream continuent après une ACQUIRE native non satisfaite (Lichii L619–653, Eglantine L589–623), ce qui n'est pas un correctif sûr à importer.

### R-03 / R-08 et reste

- R-03 : GSV 429/314/315/430 et Present recontrôlés dans document 1/2. Les fonctions TextureCache, layouts et Fermi2D ne sont pas encore requalifiées dans ce lot.
- R-04 : les trois fonctions historiques FinishTermination (lot 01), SwitchThread et WaitSynchronization sont relues. La restauration du contexte et le PC=0x4 restent non résolus ; pas de certificat de scheduling général.
- R-05, R-06, R-07 : vidéo native, audio et HLE secondaires non recontrôlés au niveau demandé.
- R-08 : le fichier Core::System entier a été comparé depuis la baseline FC27 jouable (1287/1294 lignes alignées, différences de provenance SVC uniquement ; voir document principal). Ne pas traiter la régression FC27 comme un défaut de shader sans première soumission. Les pipelines/translation/cache proprement dits restent à relire.

**Comptage lot 02 :** 8 fonctions supplémentaires homologues dans ce document, 2 extensions Ampere non homologues lues ; 36 homologues historiques + 3 extensions historiques dans le document principal. Les recouvrements entre documents ne sont pas comptés comme nouvelles fonctions. Aucun changement C++, aucune nouvelle CI ou validation PS5. R-01 est relu sur ses fonctions de référence, R-02 et R-04 restent ouverts quant à la causalité et aux dépendances ; les huit zones ne sont pas clôturées.

Suite : P0-X (teardown), pré-GPU FC27 et R-04 contexte CPU/IPC, puis R-03/R-05–08 et blocs shaders/pipeline. Le gel du build reste en vigueur.


## Lot 03 — 01/12/2026 : priorité au diagnostic de régression historique NS1

Voir le lot 03 du [comparatif principal](EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md) pour les SHAs complets, la matrice des 27 propriétaires et les comparaisons de fichiers entiers.

- Référence FC27 jouable du 27/11 : moteur e9a910cc2eb527859905484dfdcb1dfd87daa5b9, vendor 57be62ed6bcc872a850676f92f55de92ace7a290 ; 29,35 FPS, 11191 images. Nouvelle référence principale de régression.
- A (avant convergence) ffb1c046, B (convergence) d8391760, C (avant source-complet) 0ebdde69, D (source-complet) 9b240749, E 1ca19871. Fusion moteur 05fb7ee4, seconde migration 7dfd588e. Arbres récursifs complets : A→B core +188 et 70 modifiés, video/Dynarmic inchangés ; C→D +788 core, +328 video, +408 Dynarmic, zéro blob préexistant modifié dans ces sous-arbres. D→E 102 core et 8 video modifiés. Ce sont des comptages de blobs, non des fonctions qualifiées. Des propriétaires ont dû être restaurés ultérieurement : la migration n'est pas prouvée équivalente à la compilation historique.
- Ancien blocage shader HUD du 17/11 : non reproduit à l'identique, HUD 7499 mots et pipeline ready, core_loaded/gpu_started/guest_run_begin présents. Le 01/12 FC27 est attempt=4 après des sessions NS2, sans handoff ni soumission GPU échantillonnée à 10/30 s ; teardown achevé. Ancienne issue #281 (relance même processus) reste pertinente, mais cause non démontrée et aucune panne FC27 à froid établie.
- R-04/R-08 : fichiers NPDM, loader ExeFS, mémoire, CPU6 A64 et global_scheduler_context identiques au 27 ; shader HUD/générateur/présentation hôte, host_memory et memory_pages également. gpu_thread et gpu_gl_native n'ont que deux/quatre lignes ajoutées. Les dépendances et la sélection effective restent ouvertes.
- AM : ancien signal cmd9 GetLibraryAppletLaunchableEvent avant création toujours présent (self_controller 274–283). NotifyRunning et CreateManagedDisplaySeparableLayer restaurés. STPL enregistrement unique conservé. En revanche common_state_getter 442→650 lignes ; cmds 2/3/4/110/910 modifient les contrats. ApplicationFunctions 670→1037 ; FSP 656→1716 ; ACC 1724→2018. Priorité P0 au contrôle des appels/retours et des waits de ces chemins, ainsi qu'au cycle complet de destruction/réinitialisation. Ne pas neutraliser les contrôles ni revenir à des stubs aveugles.
- R-02/03 : conserver les différences NS2 et les migrations du chemin GPU relevées au lot 03, sans confondre ce problème FC27 pré-soumission avec DKB après deux admissions.
- **Statut** : lot historique transversal, 48/75 fonctions upstream et 3/3 extensions restent le compteur du lot 02. Zéro correctif C++, zéro nouveau test hôte/console, zéro lancement de build. Diagnostic de causalité et vérification de la fermeture des dépendances restent ouverts.

---

## Lot 04 — 01/12/2026 : restauration ACC et correction de l'admission SM (R-07/R-08)

Voir [lot 04 du comparatif principal](EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md) pour les lignes, blobs, 18 registres et 18 tables IPC comparés. Référence console inchangée (a1001033 + 1ca19871), 0/5 jeux jouables.

- **R-07 / ACC — défaut source démontré, corrigé :** A ffb1c046 avait 8 ports ; B d8391760 puis E 1ca19871 en avaient 6. Les classes ACC_U0/U1 existent mais leurs ports étaient absents. Restaurés par vendor `7b428e191d0fedcf57c92f02db9e9422650796b2`, moteur `018d6867a83e9282c9ada466e2093014cda3176b`. Registre source 8/8, exactement deux lignes C++ rétablies. NS1 pouvait attendre indéfiniment, NS2 pouvait obtenir un stub. Aucun appel causal précis retrouvé pour FC27 dans les logs.
- **R-07 / SM — défaut d'admission source corrigé :** l'ancien fallback NS2 confondait service absent et port réel pas encore enregistré. Lichii/Eglantine ont la même politique générale. Le correctif conserve le report IPC jusqu'à l'enregistrement de 23 services de démarrage communs et 5 spécifiques au propriétaire natif. Vendor `367a551cc23b8d7c2b0addbe088a1db29e918e63`, moteur `11e8b97e8e02de053f677b3124a45c33c4ac5597`. Les autres chemins conservent leur politique, pas de condition par jeu. Le propriétaire audio final est moteur headless/r23_audren_debug_ps5.cpp, pas audio.cpp écarté par R23.
- **R-07 — contrôle partiel élargi :** 18 autres fichiers d'enregistrements, 97→98 occurrences littérales, aucune perte ; pctl/parental_control_service.cpp ne contient pas le registre. 18 fichiers de dispatch (AM/ACC/FSP/HID/NIFM/NS) comparés par ID/libellé ; ne pas confondre changement de nom, ancien nullptr, rejet explicite et perte d'implémentation. Autres propriétaires/corps IPC à relire.
- **R-04 / R-08 — exclusion de fausse piste :** G19 kernel_standard.cpp actif conserve le correctif de fermeture Lichii #1417 et son blob est identique au 27/11 jouable. Le kernel.cpp non sélectionné ne doit pas être patché pour ce défaut.
- **Validation :** test C++20 isolé de la règle SM sur deux configurations réussi ; inversion exacte de la modification pour le matérialiseur vérifiée, registre ACC 8/8. Pas d'IPC intégral, pas de compilation PS5, aucun résultat console nouveau. FC27 et Z-A restent à requalifier ; PC=4 MKW/Pokopia et retraite GPU DKB restent ouverts. 48/75 fonctions upstream et 3/3 extensions demeurent le compteur du lot 02. Build natif gelé.


---

## Lot 05 — 01/12/2026 : complément APM/AM/ARP au correctif SM (R-07/R-08)

Voir le [lot 05 du comparatif principal](EDEN_ENCORE_COMPARATIF_RUNTIME_LIGNE_PAR_LIGNE_NS2_NS1_2026-11-26.md). Source active : vendor `a97832052f0c9aec83b98ac1f5d62d29b0d83bfe`. Les preuves historiques des lots précédents restent intactes.

- **R-07, SM : omission confirmée et corrigée.** libnx ouvre apm avant appletOE ; les propriétaires AM/APM/Glue actifs publient les sept ports supplémentaires (apm, apm:am, apm:p, apm:sys, appletAE, arp:r, arp:w). Les ports réels doivent attendre leur enregistrement, pas être remplacés par des stubs NS2. 35 noms au total (30 communs et 5 natifs conditionnels) ; NS1 et noms inconnus inchangés. Matérialiseur : vérification exacte du prédécesseur du lot 04. Deux tests C++20 isolés passés ; pas de staging complet, pas de test IPC intégré, pas de build ni test console.
- **R-08, AM :** PopLaunchParameter, EnsureSaveData, GetDesiredLanguage, CreateManagedDisplaySeparableLayer inchangés depuis ffb1c046 ; NotifyRunning reste true et le signal GetLibraryAppletLaunchableEvent précède toujours la création. Cache storage et limites de sauvegarde dépendent désormais du NACP enregistré par ARP ; vérification dynamique à compléter. Le nouvel état HDCP et les changements de visibilité ne sont pas prouvés responsables du blocage. ARP sans mutex : AM/ACC/Glue partagent le cœur invité 3, aucune course effective démontrée ; pas de correctif spéculatif.
- **Statut :** 48/75 fonctions upstream et 3/3 extensions inchangées ; aucun nouveau jeu qualifié. Les 27 homologues restants, le PC=4 MKW/Pokopia, la retraite GPU DKB et le blocage FC27/Z-A restent ouverts. CI vendor précédente 46731595846 success ; couple nouveau non qualifié. Gel natif et console maintenu.


---

## Lot 06 — 01/12/2026 : affinité CPU virtuelle et limites du diagnostic (R-07/R-08)

- **CPU/JIT :** comparaison FC27 jouable moteur e9a910cc / vendor 57be62ed contre 7885fefc / a9783205 : 26 fichiers x64 maintenus et 8 variantes G11 identiques, ainsi que PhysicalCore, core/memory.cpp, host_memory.cpp et memory_pages.cpp. Pas de rollback général JIT. Les dépendances et la compilation intégrale restent à qualifier.
- **Défaut C++ corrigé :** les SVC CreateThread et SetThreadCoreMask importaient un pliage 6/7 -> 0/1 avant le mapping KThread ; le propriétaire CPU6 Encore mappe explicitement 6/7/63 sur le coeur système 3. Valider l'identifiant/masque virtuel original contre les droits NPDM et conserver ces valeurs jusqu'à la translation KThread. Vendor `7393ab01a5c1a237fa2dd24128aa0198600af1ae`. Préserver le handoff StartThread, les références et les attentes existantes. Aucun traitement spécifique par jeu.
- **Contrôle :** test C++20 isolé du prédicat et du mapping, avec droits NS1, 6/7/63, refus sans permission, masques mixtes et bornes, réussi (-Wall -Wextra -Werror). Contrôle structurel des deux SVC réussi ; le test source existant est adapté. Ni TU native intégrale, ni CI du nouveau couple, ni validation console ne sont établies.
- **Logs 01/12 18h31 :** MKW (0400C3F00006E000) exécute 33 commandes GPU Worker tracées avec résultats succès avant PC=4 ; Pokopia (0400A3A01EE4C000) atteint GpuSession 22 avant PC=4, sans commande Worker tracée dans sa session. Ces frontières ne prouvent pas que le dernier IPC cause le crash. Z-A et FC27 ont classified=0/active=0 dans la trace ; absence de suivi NS2 ne signifie pas absence de SVC. Aucune erreur explicite de lecture courte IStorage dans stderr. Ne pas unifier arbitrairement ces causes.
- **Statut :** correction d'une divergence de contrat CPU démontrée, causalité des cinq échecs console non démontrée. 48/75 et 3/3 inchangés ; aucun build PS5, aucun jeu requalifié. Gel maintenu.


---

## Lot 07 — 01/12/2026 : restauration de la cadence StartThread NS1 (R-07/R-08)

- **Référence :** FC27 jouable e9a910cc / 57be62ed : StartThread lançait le thread, conservait la référence des workers moins prioritaires sur le même coeur et rendait la main. Le handoff IPC de 20 ms existait déjà. Lichii 30f4b72f et Eglantine 75a552ff ajoutent un délai de premier SVC pour répondre à un problème de réutilisation des arguments de pile au démarrage d'un titre NS2 ; ils l'appliquent globalement.
- **Correction ciblée :** vendor `f26993a9001f6e1f6e8cfa0ef5319796c6828080`. Préserver le handoff historique des deux générations ; réserver les nouvelles attentes au premier SVC (10 sleeps / attente intercœur de 5 ms) aux processus dont le NPDM effectif est NS2. Pas de Title ID ni de nouveau mode. Restauration de la cadence connue NS1, non preuve de causalité du chargement infini.
- **Tests effectivement exécutés :** C++20 isolé avec doubles de Kernel/KThread, -Wall -Wextra -Werror : conservation des références NS1/NS2, NS1 sans attente nouvelle, NS2 arrêt au premier SVC, borne de dix attentes, terminaison, handle invalide et erreur Run. Contrôle structurel du source candidat. Lot 06 : prédicat/mapping isolés également exécutés et passés. Aucun test de l'ordonnanceur PS5 réel, aucune compilation native ni validation console.
- **Exclusions et limites :** server_manager.cpp actif identique au couple du 27/11 (blob dd6dc2d8359ac14d36526a9dc88905cabf36a798) ; mécanisme de report SM historique conservé. Matérialiseur général : empreintes dérivées des propriétaires actifs, staging intégral non exécuté. Z-A et FC27 ont classified=0 dans les logs ; cela ne prouve pas une erreur de génération. 48/75 et 3/3 inchangés. Gel natif maintenu.


---

## Lot 09 — 01/12/2026 : restauration des requêtes VI de démarrage (R-07/R-08)

- **Perte confirmée :** `system_display_service.cpp` de la convergence NS1 (a81ff473, blob 24dc89bb89b0fb7e58da18acd1cb645c02da69e3, identique au propriétaire b7dfe198) écrasé par d6f0cbc2 lors de la préservation des anciens propriétaires (blob 0956053dcf71896b1acea9ebdcc6958711ce6577). Les déclarations sont restées dans le header mais les commandes 1200, 1202 et 1203 ont perdu leurs corps et leurs dispatchs. La commande 3000 a aussi perdu la cohérence docké/portable.
- **Correction runtime :** vendor `e22add31f39da68d5d929b2087f7e0678b782e28`. Reprise exacte des trois requêtes (Z min/max 1/255, résolution logique selon Settings::IsDockedMode) et ListDisplayModes de l'ancien propriétaire NS1. Les autres chemins, notamment le transport shared-layer et les refus/stubs, ne sont pas modifiés dans ce lot. Contrat libnx vi.c : IDs 1200/1202 avec sortie s64, 1203 avec deux s32. Les valeurs 1/255 sont le comportement antérieur Encore, non une nouvelle preuve matérielle.
- **Sélection :** src/core/CMakeLists.txt sélectionne system_display_service.cpp ; tools/prepare-build.sh copie le propriétaire canonique et le contrôle de fermeture impose l'identité des octets. Pas de nouveau chemin. Vérification du diff inversé exact : réussi. Aucune compilation C++ ni CI hôte ciblée ni console exécutée pour ce lot.
- **Autres constats :** window_system.cpp ne diffère de l'ancien propriétaire que par le filtre du message Capture ; display_layer_manager.cpp ne réapplique plus systématiquement z=1 après attribution du z explicite (pas de rollback spéculatif). VI Container, Conductor et vi.cpp inchangés par rapport aux propriétaires historiques correspondants. Les fonctions de capture et fenêtres rejetées explicitement dans AM ne sont pas rétablies en faux succès.
- **Statut :** perte source démontrée et corrigée ; aucune attribution directe des cinq échecs console à ces commandes. 48/75 et 3/3 inchangés. Gel natif maintenu. Les autres handlers VI écrasés par d6f0cbc2 (notamment les refus explicites) restent à comparer sans modifier arbitrairement la sémantique NS2.


---

## Lot 10 — 01/12/2026 : réconciliation ciblée du propriétaire AM commun (R-07/R-08)

- **Périmètre historique vérifié :** d6f0cbc2, parent dc46d054, 130 fichiers modifiés (100 + 30 sur les deux pages GitHub), 2576 ajouts et 9086 suppressions. Ce sont des changements, pas 130 bugs prouvés. Ne pas annuler en bloc les adaptations natives. Les blobs de k_condition_variable.cpp (03338125), svc_condition_variable.cpp (550df0c5) et svc_synchronization.cpp (15937d31) sont déjà revenus aux octets du parent dc46d054 ; ne pas les restaurer une seconde fois.
- **Perte AM confirmée et corrigée :** applet_common_functions.cpp avant d6f0cbc2 blob 8ca50eba, puis blob 5ffec23b. Vendor `c5c1c7458fb8d78ba55857c3f8c84700cbe8e894`. Réintégration de neuf handlers (0/40/52/60/61/62/80/81/310) et des corps stateful 50/51, à partir du prédécesseur. Les déclarations et états Applet correspondants sont toujours présents ; les états sont protégés par applet->lock. Résolution logique cohérente avec VI selon docked/undocked. Les requêtes d'état thermique/batterie restent des états invités, pas des capteurs PS5. SwitchBrew AM_services confirme le contrat de 40 (deux s32), 50/51 et 52 (bool) et les IDs de 80/81. Ce service est exposé par les proxies système/bibliothèque/overlay ; aucun appel causal dans les traces console consultées.
- **Contrôle :** diff inverse exact, déclaration de chaque handler et présence des champs état vérifiées ; CMake liste le propriétaire canonique. Aucune compilation C++ ni exécution hôte ou console de ce lot. Les canaux de stockage et les politiques GPU/CPU non qualifiés ne sont pas modifiés.
- **Restant :** SM CopyFromCurrentDomain (cmd 1) a perdu son dispatch et son corps ; vérifier réservation/échec de création de session avant restauration. Trois alias VI GetDisplayServiceWithProxyNameExchange perdus ; vérifier leur ABI, ne pas introduire d'élargissement de droits. APM rejets explicites perdus, sans nouvelle preuve de causalité du boot. Les traces stderr du 01/12 18h31 ne contiennent pas de mention des trois interfaces/commandes recherchées.
- **Statut :** défaut source corrigé, causalité des cinq échecs non établie, 48/75 et 3/3 inchangés. Gel natif maintenu. P0 reste la priorité ; ne pas assimiler restauration d'états secondaires à un démarrage validé.


---

## Lot 11 — 01/12/2026 : contrat de retry AM à l'enregistrement des applets (R-07/R-08)

- **Défaut source :** all_system_applet_proxies_service.cpp : dc46d054 (23a42cfb) utilisait AM 201 pour trois chemins d'ouverture prématurée ; d6f0cbc2 a réintroduit UNIMPLEMENTED + ResultUnknown (437032c2). Le chemin appletOE actif conserve AM 201. Le SDK libnx nx/source/services/applet.c (blob d198dd2016812a6f26d647e6b931fc836775d6e1, boucle appletInitialize) traite exclusivement 0x19280 comme erreur temporaire et sélectionne les commandes 100, 200/201, 300 et 350 suivant le type d'applet.
- **Correction runtime :** vendor `bd172c27eaf7e49fccb58632ce37f6b61c1efdec`. Les quatre ouvertures appletAE retournent AM 201 seulement si l'applet n'a pas été trouvée ; le chemin réussi et les arguments restent identiques. Trois restaurations historiques et extension cohérente au quatrième chemin 350, étayée par la boucle SDK commune. Aucune modification du délai d'attente invité, de la permission ou de l'ABI des proxies.
- **Vérifications :** quatre branches contrôlées dans le source candidat, diff inverse exact, propriétaire listé par src/core/CMakeLists.txt. Aucun test compilé ni build natif ni console dans ce lot. Ce défaut de contrat peut bloquer l'initialisation d'une applet mais n'est pas attribué directement aux cinq échecs du 01/12.
- **Autres constats :** CopyFromCurrentDomain absent également chez Lichii 30f4b72f et Eglantine 75a552ff. Ne pas réintroduire l'ancienne création de session sans traitement fiable des limites et erreurs ; elle utilisait AddMoveInterface avec assertions. VI WithProxyNameExchange : SwitchBrew Display_services documente un u32 pour vi:u, mais u64 + u32 pour vi:m ; l'ancien alias manager ne suffit pas. La propagation des permissions dans IApplicationDisplayService reste à contrôler avant réactivation. ApplicationAccessor, AudioRendererManager et SettingsServer ont déjà retrouvé leurs blobs du parent dc46d054. Pas de rollback de ces propriétaires.
- **Statut :** correction ciblée intégrée ; 48/75 et 3/3 inchangés. Gel natif conservé.


---

## Lot 12 — 01/12/2026 : réconciliation des requêtes NS de contenu (R-07/R-08)

- **Pertes confirmées :** d6f0cbc2 a remplacé les propriétaires NS read_only_application_record_interface.cpp (a0829982 -> 8ce7851a) et document_interface.cpp (36705cc9 -> 51a1e46c). Les déclarations sont conservées. HasApplicationRecord renvoyait toujours vrai, IsDataCorruptedResult toujours faux ; IDocumentInterface 21 était redevenu NULL, 2524 avait disparu.
- **Correction runtime :** vendor `4b8f27d7edf8c14f5607912a2fa3109f0e44831a`. HasApplicationRecord utilise ContentProviderUnion::HasEntry avec Program comme le handler 910 d'IApplicationManagerInterface (contrat commun SwitchBrew NS_services). Cela inclut les fournisseurs manuels et externes, et évite de construire une nouvelle instance ApplicationManager avec ses événements uniquement pour la requête. IsDataCorruptedResult : module FS, description 4000..4999 inclus (SwitchBrew Error_codes). Restauration des cmd21/2524 du propriétaire NS1 antérieur, avec priorité mise à jour/base, slots installés NAND/SD, chemin registered et contrôle de taille/terminaison du buffer. Les préfixes sont reconnus par fsp_srv.cpp actif. Pas de nouveau chemin hôte ni de fausse représentation des contenus externes.
- **Limites volontaires :** le corps de la cmd23 est inchangé (ancien succès simulé), car les sémantiques de résolution/redirection des contenus externes et des documents manuels restent à qualifier. Cmd2524 est la variante historique HOS19+ ; NS2 101 possède une sortie supplémentaire, reste ouvert et ne doit pas être aliasé sans ABI. Pas de rétablissement du rejet 1 dans ce lot.
- **Contrôles exécutés :** comparaison des signatures headers identiques, propriétaires listés dans CMake, diff inversé exact pour les deux requêtes record, corps document repris du parent avec cmd23 préservée. La création GitHub du premier arbre a échoué sur timeout 422, création incrémentale réussie ; contrôle du commit candidat et du gitlink avant publication. Aucun test compilé ni build natif ni console dans ce lot. Pas de preuve directe que ces requêtes expliquent les cinq échecs du 01/12.
- **Statut :** pertes de fonctionnalités corrigées ; complétude NS2 non revendiquée ; 48/75 et 3/3 inchangés. Gel natif conservé.


---

## Lot 14 — 01/12/2026 : indépendance du contrat de démarrage NS2 et du traceur SVC

- **Frontière réelle :** stderr console 01/12 18h31 : EDEN_MAIN_STACK_MAP query=ok pour MKW (197), Pokopia (601), Z-A (899), FC27 (1134). MKW/Pokopia ont en outre exécuté des IPC avant le PC=4 ; SP et LR mappés au moment du défaut. Ne pas attribuer ces crashs à une absence de pile ou de thread principal. Pas de preuve d'un KProcess::Run rejeté dans ces traces.
- **Propriétaire actif :** CMake natif dual NPDM sélectionne explicitement encore-active/eden/src/core/hle/service/os/process.cpp, blob be6874e3 identique à l'ancien ns2-runtime/process du vendor 57be62ed. AppletManager et CpuManager identiques aux références figées historiques contrôlées. Ce défaut est antérieur à la migration, pas un écrasement nouveau.
- **Correction runtime :** vendor `90ab76ac858f8fe4a78657abf68a8484ba6535c8`. Process::Run choisit le traitement d'échec NS2 d'après KProcess::IsSwitch2() (NPDM effective) au lieu du PID global du traceur. Le rollback déjà existant reste identique ; NS1 et les applets frontend sans KProcess restent inchangés. L'absence ou le remplacement du traceur ne doit plus convertir un refus de démarrage NS2 en faux succès. Aucune modification du scheduler, de l'ordre GPU ou des permissions.
- **Qualification :** diff inverse exact et propriétaire CMake vérifiés. Extension du test existant tools/ns2/check_h01_process_filesystem_rollback_host.py (11 scénarios, dont erreur Run sans trace ou avec trace d'un autre PID, préservation de cet autre PID, succès sans trace et NS1). Le test extrait les corps runtime et les exécute sur des doubles kernel/FS, pas le véritable KProcess PS5. Le workflow h01-process-fs-rollback.yml existant est déclenché par push vendor sur main ; résultat à contrôler, aucun test compilé achevé au moment de ce commit. Aucun build natif ni console.
- **Restant :** les appelants AM peuvent ignorer le booléen Run ; le contrat générique NS1 sur échec de Run reste historique et non qualifié. Les traces actuelles n'établissent pas que ce correctif explique les cinq blocages ; priorité à la causalité du PC=4 et au démarrage invité. Ne pas reclasser Z-A par Title ID. 48/75 et 3/3 inchangés.


---

## Lot 15 — 01/12/2026 : fermeture du registre de propriétaires et résultat H01

- **Qualification H01 du lot 14 :** run 46755454390, job 143029635573, succès Clang/GCC O0/O2 sous UBSan. Les 11 scénarios du test à doubles kernel/FS passent. AM UID CMIF et QA Python/JS également verts. Pas de compilation native.
- **Échec réel :** run 46755454563, job 143029637535, étape stricte source layout : cinq divergences TU introduites par les lots 09/10/11/12 non déclarées dans active-tu-overrides.txt. Aucune entrée déclarée obsolète. Ce défaut de suivi est de notre fait ; il ne signifie pas que les cinq unités sont absentes du graphe CMake.
- **Correction du registre :** vendor `664c02be05ea729656a95d81e0f10dee8736ad6c`. Cinq entrées précisément identifiées par le job, chacune avec blob actif différent du blob figé et chemin listé par src/core/CMakeLists.txt. Registre trié et unique : 292 -> 297. Diff exact de cinq ajouts, aucun retrait, sources/ figé et contrôle strict inchangés. Nouveau contrôle vendor requis ; résultat non acquis au moment de ce commit.
- **Statut :** aucune modification C++ supplémentaire dans ce lot, 10 lots runtime cumulés, aucune nouvelle validation console ; gel natif maintenu. Ne pas confondre CodeQL vert avec fermeture du graphe ou validation C++.


---

## Lot 16 — 01/12/2026 : cohérence NS pour le programme effectivement chargé

- **Qualification lot 15 :** run 46756440416 terminé avec succès, y compris contrôle strict des propriétaires. Le contrôle H01 du lot 14 est vert sur son SHA, non une validation console.
- **P0 traces existantes :** Pokopia atteint GSV 21/22 sans résultat de service détaillé ; MKW atteint 33 résultats worker réussis dont 101/211. Le transport MOVE de 12/22 est déjà prévu ; aucune raison établie de l'inverser. L'ancien framework HLE ignore le retour de publication IPC sur son chemin générique ; défaut à réconcilier avec le contrat SendReplyHLE et les rollbacks avant changement transversal. Pas de preuve qu'il cause les PC=4.
- **Régression induite à prévenir :** le lot 12 rend les deux requêtes HasApplicationRecord cohérentes mais dépendantes des entrées NCA. Le chemin NUP/extrait charge un programme réel sans nécessairement créer d'entrée Program dans ContentProviderUnion ; preuve du chemin NUP dans headless/main.cpp et nup_v1_native_loader.cpp et getter Core::System::GetApplicationProcessProgramID (0 si aucun processus). Une requête portant sur le programme exact chargé ne doit pas produire un faux négatif.
- **Correction runtime :** vendor `ebc9947804e77006ed81dfa3e884bac827d379a4`. Prédicat partagé HasApplicationRecordForProgram : ID non nul ET (entrée Program réelle OU ID exact de l'application chargée). Utilisé par les commandes NS 0/910 et GetApplicationRecord. Aucun faux NCA, aucun alias de famille de Title ID, aucun élargissement de droits. La liste et le comptage des contenus restent inchangés ; l'énumération NUP hors session est un problème distinct. Les deux TU sont déjà déclarées dans active-tu-overrides.txt ; aucun nouveau chemin actif.
- **Vérifications :** diff candidat des trois fichiers, déclaration Core::System disponible, manifeste des deux TU, prédicat reproduit à l'identique sur doubles Core/Provider compilé Clang et GCC C++20 O2 avec warnings fatals et UBSan : 8 assertions passent (zéro, inconnu, installé, chargé seul, coexistence, autre ID, fin de session). Ce test isolé n'est pas une compilation des TU réelles ni un test NUP/console. Causalité des cinq échecs non établie. Gel natif conservé.


---

## Lot 17 — 01/12/2026 : lecture cohérente des canaux suspendus par VI2

- **Qualification lot 16 :** sécurité/qualité, QA Python/JS et AM save UID verts ; CodeQL en cours lors du contrôle initial. Aucun build natif.
- **Comparaison propriétaires natifs e9a910cc/57be62ed -> 9bb0f3c4/ebc99478 :** file GPU inchangée ffa4ce4a ; worker e8279342 -> bc1209a5 (marqueur TLS du thread), ChannelState dd30183f inchangé, GPU natif 9347e606 -> 490f6f08 (requête scheduler). Scheduler 9a34c1c8 -> 0b192bbd, Puller b893005e -> 4698b1e6 et NVDRV GPU 5bd4ede7 -> aecba457 ont des évolutions fonctionnelles ; NvDisp sélectionne désormais le propriétaire ce3fb462. Ne pas annuler en bloc les correctifs postérieurs.
- **Défaut source :** HasCpuBlockedNativeChannels lit le pending_native_acquire mutable avec le seul verrou pending_guard. Push modifie le pusher sous gpu_submit_guard avant de prendre pending_guard ; un canal déjà suspendu peut être observé pendant cette mutation. VI2 appelle la requête depuis son attente de fence. Lichii 30f4b72f et Eglantine 75a552ff ont une autre architecture de dispatch ; pas de backport mécanique.
- **Correction runtime :** vendor `14e15a5bb1354ffb1e8eda8970bdc5676c498e1b`. Prendre en try-lock le verrou d'exécution GPU puis celui de la liste, même ordre que le dispatch/replay. Sur contention, aucune preuve positive de dépendance CPU ; VI2 rééchantillonne dans son attente bornée existante. Pas de changement de fence, de timeout, de publication, de politique de retrait ni de chemin de soumission NS1. Les deux fichiers scheduler sont les propriétaires canoniques sélectionnés par CMake ; la TU est déjà dans le registre d'overrides.
- **Contrôles :** diff inverse exact, extension du test source ns2_gpu_identity_mapping_source.py. Son exécution complète n'a pas été faite localement. Fonction recopiée dans un modèle C++20 à doubles : Clang/GCC O0/O2 sous UBSan, quatre exécutions réussies ; contrôle liste vide, payload absent, état CPU bloqué ou non, contention des deux mutex par un autre thread, nouvel échantillon après libération. Pas de TSan, de compilation du vrai scheduler ou d'exécution PS5. La contention peut retarder la détection positive ; ce choix conservateur évite de bloquer Present sur le GPU.
- **Restant :** l'accès NvDisp à un Session* emprunté reste à examiner avec les durées de vie NvMap et l'ordre des verrous ; aucune modification spéculative. La correction VI2 intervient après l'initialisation GPU ; aucun lien démontré avec le PC=4 avant première soumission de MKW/Pokopia ou les chargements infinis NS1. Gel natif conservé.


---

## Lot 18 — 01/12/2026 : chemin AM de langue et correction du référentiel loader

- **Qualification lot 17 :** sécurité/qualité, QA Python/JS et AM save UID verts ; CodeQL encore en cours lors du contrôle initial.
- **Référence réellement compilée e9a910cc/57be62ed :** les dix TU k_page_table_base, k_shared_memory, k_memory_manager, k_address_space_info, svc_physical_memory, k_spin_lock, NvMap core/device et BufferQueue producer/consumer ont des blobs identiques aux propriétaires canoniques actuels. Les sources NVDRV interface cpp/h et NvMap.h sélectionnées sont également identiques. Ce constat ne garantit pas l'identité globale des en-têtes et options.
- **Rectification de la comparaison loader du lot 13 :** CMake natif e9a910cc choisissait ns2-runtime/metadata, et non eden-core pour les trois TU finales. Les véritables anciens blobs program_metadata.cpp 47ead1cc, deconstructed_rom_directory.cpp bb99dcca et nso.cpp 97d69835 sont identiques aujourd'hui. Les différences observées avec eden-core n'étaient donc pas des régressions du loader natif.
- **Défaut AM de démarrage :** GetDesiredLanguage et GetMainAppletApplicationDesiredLanguage effectuent une recherche non bloquante SM de ns:am2, qui peut retourner nullptr, puis construisent un IApplicationManagerInterface avec neuf événements kernel sans nécessité. Les deux méthodes de langue de ce manager délèguent déjà directement à IReadOnlyApplicationControlDataInterface, dont le constructeur ne crée aucun événement. La référence du 27/11 avait déjà sept événements dans le manager. L'accès indirect et nullable est historique.
- **Correction runtime :** vendor `b7a45b37d9b2b69193787fe1d49b67dc2efaf0bf`. Les deux appels AM construisent seulement l'interface NS en lecture seule et gardent les mêmes deux appels typés, erreurs R_TRY, masques de langues, conversion et diagnostics. Aucune modification du CMIF, du registre SM, des permissions ou de la logique de choix de langue. Le propriétaire library_applet_self_accessor, nouveau divergent intentionnel, est déclaré dans le manifeste trié (297 -> 298) ; sources/ figé.
- **Contrôles exécutés :** comparaison des diffs inverses exacts, vérification des deux délégations NS et du constructeur sans événement, des trois TU listées par CMake et des ancres existantes de vérification du retour de langue. Pas de compilation C++ ni test console dans ce lot. Le test historique ns1_r23_126_uuid_sha1.py épingle déjà un ancien blob antérieur à la convergence ; son workflow n'est pas déclenché par push sur main. Ne pas le confondre avec une validation actuelle. Aucune preuve que l'appel de langue est la cause des cinq blocages ; le bénéfice certain est la suppression de cette dépendance nullable et des neuf événements inutiles par appel. Gel natif conservé.

### 2026-12-02 — R-02 : attente inter-listes NS2 et progression du worker

Console de référence moteur `1f12f8ff`, vendor `99747f5a` : FC27 à nouveau jouable, Pokopia atteint deux GPFIFO et trois classes Ampere puis boucle syncpt ; MKW PC=4 avant première soumission, DKB et Z-A sans gameplay. Le correctif historique `80468e0d` / `8d3eaa48` rendait l'attente de retraite annulable mais gardait le worker GPU dans une boucle CV sous le verrou d'exécution du Scheduler. Le vendor `f9c90526cf48c40c660bd61651096666d0dc7b20` conserve le callback strict de retraite, le stocke par release/acquire et expose l'attente au mécanisme de parking natif existant. Les autres canaux peuvent progresser sans dépasser la fence sur le canal bloqué. Aucun changement de la politique Maxwell. CMake sélectionne le DMA normal canonique avec PS5_NATIVE. L'oracle G20 inverse exactement ce delta avant son contrôle historique ; le témoin joint exerce Step, parking et reprise avec callback contrôlé (pas une preuve console). **Cause exacte du blocage Pokopia non établie, CI et PS5 non encore qualifiées ; aucun build natif déclenché.**

### 2026-12-02 — P0-L NUP : relation inverse base native / update legacy

Reprise ciblée du comparatif principal : 48/75 blocs historiques explicitement recontrôlés, 3/3 extensions ; aucun nouveau score global revendiqué. La voie NUP moteur est indépendante du loader NX vendor. Lichii `0288882f36692a94b56fa85177abdad0ec8be59d`, `src/core/file_sys/nup_container.cpp::SelectProgram`, conserve le programme base NS2 vérifié quand l'update porte l'exécutable NS1 correspondant (index 1). Encore `headless/nup_v1_native_content.cpp::ExeFS` possède déjà cette sélection, mais `headless/nup_v1_vfs.cpp` n'admet que le croisement inverse 01 base / 04 update. Le fixture existant native-base-legacy-update déclare en réalité 01 pour les deux packages. Le delta autorise uniquement une base déclarée 04 d'index 1 et une update 01 de la même famille basse ; les contrôles d'identité NPDM restent inchangés. Nouveau fixture 04/01 et deux contre-exemples (famille étrangère, index 0). L'ancien fixture reste intact. Ce n'est pas une preuve de cause pour Z-A : le dernier log console atteint déjà guest_run_begin et la génération effective reste à établir. Aucun test de cette révision exécuté au moment de ce relevé ; aucun build PS5 déclenché. Les autres 27 blocs du registre historique restent à réconcilier.

### 2026-12-02 — P0-V01 / P0-X05 : progression CoreTiming et destruction VI2

Écart Encore constaté lors du contrôle de l'annexe VIII : `ServiceFrameworkBase::HandleSyncRequest` conserve `lock_service` durant Present ; `WaitForPresentFence` dépend du timeout KHardwareTimer, lui-même exécuté par CoreTiming. Le callback périodique NativeVi2Release appelait LockService() sur ce même thread. Un service occupé pouvait donc empêcher l'horloge de produire le réveil attendu. Le callback conserve une référence forte temporaire à IVi2Session : sa dernière libération pouvait aussi appeler le destructeur sur CoreTiming, où UnscheduleEvent(Wait) attend advance_lock déjà détenu par Advance. Lichii `0288882f` et EglantinePS5 `75a552ff` utilisent d'autres propriétaires de retraite ; leur modèle de liste vsync partagée confirme qu'il faut vider la liste sous son mutex avant de fermer les événements. Aucun retour de succès permissif ni remplacement de fence.

Candidat vendor `0adeaaf4e93275fdccc50c0a9b09434ac70d94b2` : tentative non bloquante sur le mutex de service dans le poll ; si occupé, aucun buffer n'est libéré et le timer réessaie. Désarmement NoWait des deux timers à la destruction ; le poll ne peut plus promouvoir sa référence faible et la liste vsync est vidée sous le verrou avant fermeture. Le témoin existant check_native_vi2_present_release_order_host.py extrait le véritable callback, impose une contention inter-thread et vérifie la reprise après déverrouillage ; garde source sur l'ordre de destruction. Qualification en attente, aucun nouveau résultat console. Lien avec le watchdog DKB/Pokopia plausible mais non démontré : aucun Present accepté n'a été établi pour ces sessions. Aucun build natif déclenché.

Complément : IVi2Session possède un shared_ptr vers IGraphicsSupervisor ; son destructeur appelle aussi NativeSyncptState::Shutdown, dont UnscheduleEvent(Wait) peut joindre le même advance_lock. Le contrat historique CoreTiming des deux forks présente la même attente bloquante. Candidat vendor `725e66f752a0fb9f7d7ae2572551ff26ccbce631` : garde de portée par thread et par instance d'horloge dans Advance, auto-annulation sans auto-attente ; retrait de la file et incrément de séquence inchangés, attente inter-thread conservée. Le TU canonique modifié est déclaré dans active-tu-overrides.txt. Le témoin existant VI2 exécute en plus le corps réel UnscheduleEvent et la garde avec une file hôte minimale : annulation interne, imbriquement de deux horloges, attente externe et NoWait. Aucun résultat de qualification de ce candidat encore disponible. La retraite GPU du superviseur reste un contrat séparé.

Complément P0-V01 : `CoreTiming::Advance` conservait en tête de file un événement échu dont le weak_ptr avait expiré, provoquant une boucle sans progression sous les deux verrous. Lichii `0288882f`, `src/core/core_timing.cpp::AdvanceEvents`, retire explicitement ce nœud. Candidat vendor `1101f8a706c804f7898ed9013357a664fd46e5a3` : suppression du seul événement expiré, ordre des événements vivants inchangé. Reproduction locale du corps Advance avec file hôte minimale : GCC/Clang O0/O2 + UBSan, ancienne version 4/4 timeouts, version corrigée 4/4 succès ; un événement ponctuel et un événement périodique expirés précèdent deux événements vivants. Le témoin existant extrait désormais Advance lui-même. Qualification du témoin complet, CI et console encore en attente ; aucun build PS5 déclenché. Aucun lien causal démontré avec un Title ID particulier.

### 2026-12-02 — P0 GSV TIPC 427 : retraite d'image native

Le propriétaire réellement sélectionné par CMake est `video_core/gpu_vulkan.cpp` (pas `gpu.cpp`). `WaitForIdle` attend un callback CPU vide, exécutable depuis TickWork au milieu d'un draw ; il n'établit ni la retraite des listes Ampere suspendues ni celle du backend. Lichii `0288882f`, `src/video_core/gpu.cpp`, utilise également ce marqueur CPU, qui n'est pas une preuve de retraite matérielle. Vendor `040c7500f878da0ce5b17f5f4b426cab49c6aec2` : TIPC 427 final exige un reçu explicite du worker à une frontière FIFO hors dispatch, refuse les listes suspendues, et attend le fence forcé non stub du backend Vulkan déjà sélectionné (`headless/fence_manager_ps5.h`). En cas de queue abandonnée, arrêt ou absence de reçu, conserve le mapping et renvoie Busy. OpenGL natif ne prétend pas disposer du fence strict. Les références non finales restent décrémentées normalement. Ce changement ne résout pas la destruction GSV ni IGpuWorker, qui demandent un propriétaire de retraite différée ; le contrat suppose toujours que l'invité ne soumet pas de nouveau travail utilisant un mapping qu'il libère. Test hôte étendu dans le témoin GPU drain existant ; qualification CI/console en attente, aucun build PS5 lancé.

### 2026-12-02 — P0 IGpuWorker : retraite stricte et sérialisation des registres

Vendor `22833b297401dbd49969cb6c7c154d9b66713e55` : le destructeur actif sélectionné par CMake utilise désormais le reçu de retraite Vulkan avant de libérer les ressources. Une absence de reçu active la quarantaine existante au lieu de libérer les PTE/pins ; aucun nouveau succès implicite. Les parcours des slots AS et des identity mappings sont protégés par le mutex partagé prescrit par GpuWorkerSharedState, y compris l'effacement et la mise à jour des mapped_spaces ; RegisterMemory/ReleaseMemory utilisent déjà cet ordre. Le témoin existant passe à 256 combinaisons par configuration, avec Busy et exception. La quarantaine peut conserver de la mémoire jusqu'à la fin du processus ; ce n'est pas une retraite différée complète. GSV destructeur et les chemins IPC de remap restent à traiter séparément. Qualification CI et console en attente, aucun build PS5 lancé.

### 2026-12-02 — P0 GSV : exclusion NVMap lors de la libération finale

Vendor `47309802277a489b379a6a414820629ad4a6edb2` : les deux chemins GSV 112 et destructeur avaient un contrôle pins/dupes suivi d'un FreeHandle non exclusif. Un autre propriétaire NVMap pouvait acquérir un pin dans l'intervalle. Réutilisation de FreeHandleIfUnpinned, dont le contrôle et le retrait partagent le mutex de PinHandle/Duplicate ; Lichii `0288882f`, nvmap.cpp, conserve le FreeHandle historique sans cette primitive. La fermeture finale de session GSV est désormais conditionnée au retrait de tous les IDs de son ledger, faute de quoi CloseSession pourrait forcer le retrait refusé. Conservation en quarantaine plutôt que libération non prouvée. Le contrôle source GSV existant est aligné. Ce lot ne règle ni l'attente de retraite du destructeur, ni les échecs d'unmap vidéo, ni la récupération des verrous après une libération NVMap destructive dont can_unlock reste faux. CI/console non validées, aucun build natif lancé.

### 2026-12-02 — GSV TIPC 403 : fermeture du cycle de vie GPU

Vendor `105f8518a7fe8174504448a1e90ad12a1a4cda02` : le contexte exigeait l'absence de session native mémoire, alors que le seul CloseSession de ce propriétaire se trouvait au destructeur. Après un bind puis libération de tous les owners, 403 restait ainsi bloqué. La commande valide maintenant le paquet et tous les owners (y compris les TransferMemory), ferme son propre lease NVDRV, puis valide la transition du bootstrap. Un échec de fermeture ne peut provoquer ni seconde fermeture du lease ni nouvelle création/bind de mémoire sur cette session. Lichii `0288882f`, nx2_gsv.h, traite 403 comme une permission ; SwitchBrew documente DestroyGpuContext sans paramètres. Le témoin existant couvre la validation non mutante ; reproduction locale des méthodes avec owners simulés : GCC/Clang O0/O2 UBSan, 8192 combinaisons par configuration, toutes passent (32768 au total). Ce résultat n'est pas le TU complet PS5. Restent ouverts la retraite différée du destructeur, la récupération après FreeHandle destructif et l'échec interne de CloseSession. Aucun build PS5 lancé.

### 2026-12-02 — GSV TIPC 112 : récupération après libération NVMap

Vendor `c1ba9edc7b3544c9361484f1e2ca984dd12a9f27` : un FreeHandleIfUnpinned réussi pouvait retirer le handle alors qu'une référence hôte subsistait ou que le déverrouillage des pages invitées échouait. Le retry 112 ne retrouvait plus le handle ; le registre pouvait aussi être effacé avant la réussite du déverrouillage, avec perte prématurée du pin parent. Reprise du contrat existant IGpuWorker::ReleaseMemory : enregistrement de récupération réservé avant la mutation, référence faible, adresse/taille et état de free, reprise du seul déverrouillage. Exception destructive conservée sans second free. Le destructeur réutilise la même méthode et retente les parents tant que des enfants sont effectivement retirés. TIPC 403 et la fermeture finale refusent tout état restant. Les binds 113/114/423 refusent les IDs en retraite. Contrôles source existants alignés ; qualification hôte complète et PS5 non exécutées. Le drain du destructeur et les exceptions de retrait de pin parent restent distincts. Aucun build natif déclenché.

### 2026-12-02 — P0 démarrage MKW : alignement GSV 1510

Console `1f12f8ff` / `99747f5a`, stderr.prev 02/12 09:56 : MKW 0400C3F00006E000 exécute 1510 aux compteurs 19–31, puis les séquences 435/111/423/429/315 avant le dernier Worker 101 succès et le PC=4. Lichii `0288882f`, `src/core/hle/service/nx2_image_layout.h::Nx2CalculateNativeImageRequirements`, réserve l'exception d'alignement 4 Kio au layout mono-image kind 2 RGBA8 validé ; le reste exige max(4096, 64*block_rows). Encore réutilisait sans condition l'alignement d'admission 429 pour toute préférence reconnue par le shortcut de sizing. Vendor `6cd088075681013391f362020a599c68546172c6` corrige l'alignement de 1510 seulement (435 ne retourne que la taille), maintient les tailles multi-images existantes et applique la borne 1024 à toutes les branches du sizing. Aucun changement de la publication 429, formats, GMMU ou politique de retraite Vulkan. Témoin local des deux fonctions extraites GCC/Clang O0/O2 sous UBSan : 1296 cas par configuration, 500 contre-exemples de l'ancien shortcut, 5184 cas corrigés au total. Tests existants complétés, CI intégrale et PS5 non validées. La trace ne contient pas les préférences 1510 ni la valeur de retour : lien causal avec PC=4 non établi. Aucun build natif déclenché.

### 2026-12-03 — P0 NVDRV : accès à la réservation des syncpoints

Vendor `d72cbe72cc4a730148e1bb8705df859eba07d82a` ; propriétaire natif `encore-active/eden/src/core/hle/service/nvdrv/core/syncpoint_manager.cpp` sélectionné par native-hle-overrides.cmake (contrat check-hle-cmake-select-host.py). Les lectures de reserved/interface_managed et mises à jour min/max n'étaient pas sérialisées avec Free/Reserve. Lichii, blob `789492d441571d9c697799d2cc7f37194ca69097` du même chemin, conserve ce défaut ; correction locale. Cinq méthodes ordinaires utilisent désormais reservation_lock ; UpdateMin ne lit que l'atomique Host1x, sans prendre son mutex. CompleteSyncpoint capture max et état sous reservation_lock mais relâche avant tout IncrementGuest/Host : les callbacks peuvent réentrer dans NVDRV. Les seuls appelants NVDEC/VIC stoppent le worker et conservent leur réservation (pool syncpts_accumulated). Le contrat est précisé dans le header. Aucune modification du calcul de seuil, du wrap, du nombre de syncpoints, de la publication native des compteurs ou des leases. Le verrou ne remplace pas un lease couvrant plusieurs appels ; la libération concurrente pendant CompleteSyncpoint reste interdite par son contrat. Témoin local exécuté avec les six méthodes exactes, empreintes FNV-1a ancien eaea88cf / nouveau 9b771680, mutex réel instrumenté et Host1x simulé, GCC/Clang O0/O2 UBSan : 4/4 PASS. Ancien corps échoue au contrôle de verrouillage (exit 134). Réentrée callback, ordre guest puis host, valeurs wrap, réservation inactive (assertion simulée non bloquante) et shortfall excessif contrôlés. Extension de tools/ns2/check_native_gpfifo_preinit_host.py ; suite complète/CI à qualifier. Les traces console DKB/Pokopia 02/12 ne démontrent pas une réutilisation concurrente du syncpoint ; aucun démarrage ni gain de gameplay revendiqué. Aucun build PS5 lancé.

### 2026-12-03 — P0 NVDRV/Host1x : réutilisation d'un syncpoint pendant la retraite Vulkan

Vendor `f14fddaab5b035a9b4cb37b189fa212007171c7a` ; propriétaires actifs `encore-active/eden/src/video_core/host1x/syncpoint_manager.h`, `encore-active/eden/src/core/hle/service/nvdrv/core/syncpoint_manager.cpp`, et header moteur `headless/fence_manager_ps5.h` (sélection CMake native). ReleaseChannel attend le passage de RetireChannelAtBoundary dans la FIFO, retire le canal et ses caches, mais ne garantit pas la disparition de chaque callback Vulkan déjà en file. FreeSyncpoint invalide le lease des waits mais l'allocateur réadmettait immédiatement l'ID même si un ancien IncrementHost était encore différé. Référence Lichii, blobs `a527735aa1b3eec32d2025bf1dd4ca8b2d1cc67f` (fence_manager.h) et `789492d441571d9c697799d2cc7f37194ca69097` (allocateur) : callback par ID, pas de protection applicable directement. Correction locale : GpuRetirementLease retient un compteur atomique par ID, partagé indépendamment de la durée de vie Host1x ; copie incrémente, move transfère, destruction décrémente. SignalSyncPoint et SignalNativeSyncPoint capturent le lease avant publication de l'incrément. FindFreeSyncpoint et TryAllocateSyncpoint sautent les IDs non réservés dont un callback subsiste ; AllocateSyncpoint ne réserve plus le sentinel 0 en cas d'épuisement (assert historique conservé). FreeSyncpoint invalide toujours immédiatement les waits de l'ancienne réservation. Aucun reset de compteurs, aucune nouvelle attente GPU, pas de mutex GPU supplémentaire. Local exécuté : GCC/Clang O0/O2 UBSan 4/4 pour les trois corps extraits (lease FNV 30510019, membre e950cf8d, allocateur a404d05e avant simple actualisation de commentaire -> 2ddb0147) ; 191 IDs, quatre threads, ancienne version exit 134 sur reuse avant callback, copie/move/annulation, état partagé après destruction Host1x. Header complet sélectionné, blob Git local 57d61d4990370a61bca2a3e3a23947fa217f29eb, 4/4 GCC/Clang O0/O2 UBSan avec les mêmes leases réels et backend simulé ; tests antérieurs de publication et échec, et nouveaux cas legacy/native sync/async avec retraite bloquée et annulation. Extension des témoins existants H05 et check-vulkan-worker-fatal-drain-host.py. La qualification ne prouve pas une exécution réelle sur PS5. Limites : protège les callbacks déjà capturés avant la fermeture du canal ; ne valide pas toute provenance d'un nouvel ordre cross-channel après réallocation ; IDs potentiellement indisponibles plus longtemps, coût de rétention/copie par callback, traitement des erreurs d'épuisement des appelants legacy à revoir séparément ; aucune preuve que ce défaut cause les boucles 201/202. Aucun nouveau build natif.

### 2026-12-03 — P0 GPFIFO : contrôle du lease AS lors des reprises directes

Vendor `745b30664bcd455d0c69a1b82942f05146271c8e` ; propriétaire actif `encore-active/eden/src/video_core/dma_pusher.cpp` sélectionné par headless/CMakeLists.txt. Scheduler::ResumePendingNative appelle ResumeNativeAcquire directement avant DispatchCalls/Step ; le contrôle de native_submission_lease dans Step ne protège donc pas les polls et reprises effectués par cette entrée. Le contrôle a été ajouté avant toute reprise, après reprise du puller, puis autour du poll/lecture NVDRV, avant d'effacer le wait et d'invalider le snapshot. Arrêt système refusé avant poll, aucun nouveau verrou ni nouvelle attente ; fallback hôte et sémantique du compteur inchangés. Lichii, blob `5b85d12cb4fa7c1be5ea260ccd7389cae6aeb3ce`, comporte une autre architecture de reprise (copieur/split), sans backport direct de notre lease AS. Local exécuté : méthodes exactes FNV-1a ancien 1c697265, nouveau bc4b0e84 ; GCC/Clang O0/O2 UBSan 4/4 PASS ; ancien corps exit 134 sur reprise malgré révocation préalable. Quatre points de révocation injectés, fermeture sans poll, fence inter-listes déjà prête mais révoquée, waits ordinaires et wrap. Tests à mocks, pas de GPU réel ; contrôle d'admission, non exclusion mutuelle avec une révocation concurrente pendant un appel ; les autres garde-fous du puller et Step demeurent. Extension du témoin GPFIFO existant et de l'oracle de réversion exacte (blob précédent a41c03ac, nouveau 446b19d9). Suite CI complète non exécutée localement. Pas de preuve que le défaut explique les boucles 201/202 ; aucun gain de démarrage revendiqué. Aucun build PS5 lancé.

### 2026-12-03 — P0 NS2 GPFIFO : rafraîchir les copies après dépendance CPU

Vendor `0af785149e0a97cb205e2a4a9a8b04482c323a10` ; propriétaires actifs `dma_pusher.cpp/.h` (CMake EDEN_MAINTAINED_GPU_DMA). Lichii [9fea7d83](https://github.com/zortos293/Lichii/commit/9fea7d83791010517e413ff30438ac12020e1dc4) documente des freezes et QMD/méthodes corrompues lorsque les rings sont relus trop tard après une attente ; 29 entrées divergentes et six passes sans freeze avec resnapshot sur leur scène Hyrule Warriors. [8dcea11b](https://github.com/zortos293/Lichii/commit/8dcea11bf62fd8ad9885955280afbe2e2931819e) ajoute un copier asynchrone et un pool (non repris). Encore invalide correctement l'époque CPU/unknown mais relisait ensuite chaque entrée seulement à son exécution. Adaptation ciblée : après ResumeNativeAcquire réussi, au prochain Step, rafraîchir les listes de génération périmée dans la FIFO, y compris les arrivées tardives repérées à Push. Réutiliser les tableaux déjà alloués par NVDRV ; ne pas relire les entrées consommées/partielles, pages non mappées, GPU-dirty ; all-zero reste invalide ; garde shutdown/lease avant et après lecture, contrôle de taille, epoch publiée après le parcours. Le Step conserve sa vérification de mapping, dirty et lease ; pas de changement de dépendance GPU prouvée, pas de nouveau thread ni d'attente GPU forcée. L'hypothèse upstream est que les commandes CPU derrière l'attente sont prêtes à sa résolution ; le code ne fournit pas de verrou sur les écritures invitées et ne garantit pas chaque arrivée tardive si le ring a déjà été recyclé avant sa réception. Coût CPU supplémentaire possible en présence de nombreuses listes invalidées ; non mesuré sur console. Local exécuté GCC/Clang O0/O2 UBSan natif/host, 8/8 PASS, helper/hook/queue/push exacts (FNV 05fbb192/33dcd042/f469c0d4/5590dcd6), modèle de frontière Step et mémoire, sans le GPU complet. Contrôle sans hook : exit 134. Cas : reprise et données ring modifiées après copie, liste partielle/consommée, dirty/zero/unmapped, arrivée tardive, GPU-proven inchangé, révocation et shutdown en cours de copie, bounds. Témoin existant étendu ; réception CMake et G20 par réversion exacte des blobs cpp b36ea9bc379a0c24ec5a52dd0cdcab4456309f48 -> 446b19d9ce5eb8668c4f20fec059bddc4a15c723, h 43b1982ef0aaef61622636f981aeb1f2fc59ebcf -> 77e3423dedab55befa22374eefb91dbe9fd253a7, vérifiée octet par octet ; fixture QMD préfetch-only adaptée. La suite intégrale et CI restent à qualifier. Les traces DKB/Pokopia ne démontrent pas ce mécanisme précis ; ne pas déclarer la première complétion GPU ni le boot résolus. Aucun build PS5 lancé.


### 2026-12-03 — P0 NS2 GPFIFO : dépendance CPU satisfaite pendant SafeRead

Vendor `fdb7e8bbbbb4c46a5f82dd8148ad988aae836082` ; propriétaire actif `encore-active/eden/src/video_core/dma_pusher.cpp` sélectionné par EDEN_MAINTAINED_GPU_DMA. Suite causale locale à Lichii 9fea7d83 : GuestMemory::Read matérialise les pages disjointes dans le scratch quand TrySetSpan échoue. Si SEM_EXECUTE devient satisfait par CPU/unknown pendant ProcessCommands, l'ancien chemin SafeRead n'armait pas native_using_snapshot et continuait à décoder l'image temporaire antérieure à la résolution. Le chemin natif cohérent utilise maintenant le même arrêt au curseur exact que le snapshot; Step reprend le suffixe par SafeRead et rafraîchit les autres listes via le helper existant. Les alias directs bénéficient du même arrêt conservateur; aucune modification de l'ordre GPU prouvé, du prefetch synthétique, du chemin NS1 ou de l'ABI. Local : corps ProcessCommands (FNV-1a eaaebc99), NoteNativeAcquireResolved (ab22b724), bloc avant 81e1d2bc et après 92123c71 vérifiés sur les sources; GCC/Clang O0/O2 UBSan, 4/4 natif et 4/4 hôte réussis; avant, 4/4 natif échouent par assertion. Témoin à mémoire simulée, alias et scratch, conservation du curseur et absence de replay, provenance GPU et NS1. Les scripts d'intégrité reconstruisent l'ancien blob b36ea9bc379a0c24ec5a52dd0cdcab4456309f48 à partir de 3691612111408d8081a20470bcc264ff73bfba8d par réversion exacte. Le témoin resnapshot existant récupère désormais explicitement le propriétaire DMA (sa variable source était réutilisée par le contrôle Vulkan). Aucun résultat console ni preuve de causalité DKB/Pokopia; coût potentiel d'une relecture cohérente supplémentaire sur CPU/unknown, non mesuré. Aucun build PS5 lancé.


### 2026-12-03 — P0 NVDRV : refus de créer un canal GPU sans syncpoint

Vendor `2649497e127b018c5aba3a9d5ecb24f83b98722e` ; propriétaires actifs `encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.cpp/.h` (EDEN_NS2_NVDRV_GPU_SOURCE) et `nvdrv.cpp` (EDEN_NATIVE_NVDRV_MODULE_SOURCE), allocateur H05 maintenu et liste active-tu-overrides. Depuis f14fddaa, les IDs libres mais retenus par des callbacks Vulkan ne sont pas réallouables. Le constructeur historique, également présent dans Lichii 9fea7d83, appelait AllocateSyncpoint et poursuivait la construction malgré le sentinel 0 si l'assertion n'arrêtait pas le processus. Correction : TryAllocateSyncpoint avant allocation d'événements ou création du ChannelState ; retour sans side effect GPU si épuisé ; builder refuse de publier ce device et Module::Open renvoie INVALID_NVDRV_FD. Les trois pointeurs sont initialisés à zéro ; si un événement ou AllocateChannel échoue, libère les événements déjà acquis et le syncpoint avant propagation de l'exception existante. AllocateChannel en dernier pour éviter un owner GPU orphelin lors d'un échec événement. Chemin de fermeture normal inchangé ; aucun changement de compteurs ou d'ordre de retraite. Test local compilé GCC/Clang O0/O2 UBSan : 4/4 PASS, ancien chemin 4/4 exit 134 ; blocs exacts constructeur ancien/nouveau FNV-1a ef5575ce/9a85b90d, builder af663fb3/53a7e255, admission be9b3c7f ; modèle de ressources, pas le GPU complet. Extension du témoin existant d'admission canal avec extraction du constructeur/destructeur et du builder réel. Le comportement en cas d'échec de l'insertion map après construction reste un sujet distinct ; aucune preuve d'épuisement du pool dans les traces DKB/Pokopia. Pas de nouveau build PS5, CI et console à qualifier.


### 2026-12-03 — P0 NVDRV : publication du canal après admission du FD

Vendor `f7ebc0dca9f18a02b4931713db8717a4b2aa411c` ; propriétaire actif `encore-active/eden/src/core/hle/service/nvdrv/devices/nvhost_gpu.cpp` (EDEN_NS2_NVDRV_GPU_SOURCE). Suite du correctif 2649497e : AllocateChannel publiait immédiatement le ChannelState dans le registre GPU ; un échec d'insertion du FD ou de sessions[fd] avant OnOpen complet laissait le destructeur sans session, donc sans retraite du canal. Le constructeur réserve le syncpoint et les événements, mais OnOpen alloue désormais le canal en dernier, après insertion du FD par Module et des identités dans les deux maps. Pas de nouveau canal pour un device déjà ouvert. Le chemin de fermeture et Unbind (qui accepte nullptr) restent inchangés. Lichii 9fea7d83 conserve l'allocation dans le constructeur ; correction locale. Témoin local compilé sur les trois méthodes recopiées avec empreintes FNV-1a vérifiées sur les sources (constructeur 9b50e5be, OnOpen ab237df3, destructeur 688cdae4) : GCC/Clang O0/O2 UBSan 4/4 PASS ; ancienne version 4/4 exit 134. Cas destruction avant insertion FD, échec des deux maps, échec AllocateChannel et ouverture partagée ; GPU et ressources simulés, pas de TU intégral. Témoin existant adapté à OnOpen réel et au rollback Module::Open. Aucune preuve console que cette fuite explique DKB/Pokopia ; le cas d'échec d'une retraite GPU déjà soumise reste distinct. Aucun build PS5 lancé.


### 2026-12-03 — P0 GPU NS2 : provenance de sémaphore et réservation unique

Vendor `2715a25b1ffa4a9825ec3e06432487ac268d7d74` ; propriétaire actif `encore-active/eden/src/core/hle/service/nvdrv/devices/native_gpu_process_registry.h`, appelé par Puller maintenu (EDEN_MAINTAINED_GPU_PULLER). BeginGpuSemaphoreRelease crée une entrée non valide avec pending_releases=1 ; RecordGpuSemaphoreValue ne cherchait que les entrées valides et créait une seconde entrée pour la même clé ou abandonnait la publication si les 2048 entrées étaient réservées. Correction : réutiliser la clé exacte (processus/génération, mot physique, page GPU) quelle que soit la validité précédente, mettre à jour la valeur et valid=true sans modifier pending_releases. Aucun changement de fence, de valeur guest, de latch ou de plafond. Lichii NX2_NOTES ligne 70 et Nx2SemaphoreWaiters confirment l'importance de la publication des valeurs réellement retirées ; la table de provenance est propre à Encore, correction locale, pas de backport. Test local sur cinq méthodes extraites/recopiées dont FNV-1a contrôlés (Record avant 180214c9/après 6b36c2c1, Begin 20cb3c4a, End 79926ba4, HasPending 12d6d612, IsGpuProduced e0e6f39e) GCC/Clang O0/O2 UBSan : 4/4 anciens échouent sur la provenance saturée, 4/4 nouveaux réussissent ; identité des clés, compteur multi-release, invalidation CPU, restauration et absence de doublon vérifiées sur modèle de registre. Extension du témoin compilant le véritable header dans check_native_gpu_registration_alloc_host.py, CI à qualifier. Aucune preuve que les sessions DKB/Pokopia saturent ce registre ; aucune nouvelle validation console ni build natif.


### 2026-12-03 — P0 GPU NS2 : latch des sémaphores sur backing partagé

Vendor `1bde83442f3e56f9ab1e5976b55e352adc3ea412` ; propriétaire actif `encore-active/eden/src/core/hle/service/nvdrv/devices/native_gpu_process_registry.h`, appelé par Puller maintenu. Lichii branche nx2 `562f4cd57b5b6deec2e45e1e7c3e37db837cc7e1`, src/video_core/nx2.h Nx2SemaphoreWaiters::OnWrite, matche le mot device_address et la comparaison, pas le VA GPU. Encore exigeait en plus waiter->gpu_address == gpu_address à la publication réelle : deux VA aliasant le même mot pouvaient manquer une valeur transitoire d'acquire equal. Correction limitée au latch de RecordGpuSemaphoreValue : mot backing + comparaison dans le même ticket processus/génération. ConsumeSemaphoreWaiterLatch conserve le VA exact, backing, canal et génération ; Puller revérifie le backing avant consommation. La clé de provenance GPU reste mot + page GPU, inchangée. Local : Record avant/après FNV-1a 6b36c2c1/39efed18, Consume f1a0879e, vérifiés sur GitHub ; compilation des deux méthodes dans modèle de registre avec GCC/Clang O0/O2 UBSan, ancien 4/4 abort, nouveau 4/4 PASS. Cas alias 5 puis 6, autres mots/processus/epochs/canaux/VA à la consommation, consommation unique. Extension du témoin existant compilant le vrai header, CI à qualifier. Aucune preuve que les logs DKB/Pokopia contiennent ce cas précis ; pas de build ni test PS5.


### 2026-12-03 — P0/P1 VI2 : classification du producteur GPU en attente sur alias

Vendor `46929d53ee709b3a4eeeedef384eb67ac6d2e5f8` ; même propriétaire actif NativeGpuProcessRegistry, appelé par Puller::PendingNativeAcquireHasGpuProducer, DmaPusher::HasCpuBlockedNativeAcquire et Scheduler::HasCpuBlockedNativeChannels dans WaitForPresentFence. Suite ciblée de 1bde8344 (latch par backing, Lichii Nx2SemaphoreWaiters 562f4cd5). HasPendingGpuSemaphoreRelease cherchait exclusivement la page VA du consommateur et retournait false sur une réservation inactive même si un alias du même mot avait une release réelle en cours. Correction limitée à cette requête consultative : même génération de processus et mot device avec pending_releases non nul, parcourir les entrées jusqu'à un producteur actif. Le paramètre VA demeure compatible avec les appels existants ; les clés Begin/End, provenance de valeur, latch, mapping et fences restent inchangés. Aucun changement des délais de Present ni preuve de satisfaction d'une comparaison. Qualification locale GCC/Clang O0/O2 UBSan : 4/4 anciens abort sur alias, 4/4 corrigés PASS ; modèle compilant quatre méthodes réelles recopiées, empreintes FNV-1a HasPending 12d6d612/aa672cfd, Begin 20cb3c4a, End 79926ba4, IsGpuProduced e0e6f39e. Contrôles distincts d'autres mots/processus/générations, comptabilité par VA, pas de provenance fabriquée, fin de release. Extension du témoin existant de registre réel, CI à qualifier. Reste à mesurer le pacing VI2 réel ; une release en attente n'est pas une preuve de satisfaction de l'acquire, risque de prolonger une attente Present déjà bornée. Aucun résultat PS5 ni preuve que DKB/Pokopia présentent ces alias ; aucun build natif lancé.


### 2026-12-05 — P0 VI2 : continuité de présentation Linux et contenu encore uniforme

- Moteur `c3295b17aacdc1f3a2d64cad9e74e6ab28930d10` / vendor `40e4e685cf7bc44aba48a61c15b73975134edc1d` : TestBench [47451457904-4](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-4.md), 1520 unités Linux. NCES et Cave Story terminent `HEADLESS_COMPLETE PASS`, sans TIMEOUT. Respectivement 381/263 VI2 acceptées, 368/263 swapchain, 367/262 restitutions disponibles, huit captures uniformes chacun. 2048 NS1 non uniforme, arrêt propre. Ce n'est pas une validation PS5.
- Contrat OunceVK `f5afcd2`, `src/nouveau/vulkan/nvk_wsi.c` : le pitch GSV vient de `row_stride_B / 64`. Le présentateur Encore recalculait le pitch à partir de la largeur visible. La correction suivante conserve le pitch NS2 au décodage et à la copie Vulkan, sans changer l'upload NS1. Témoin négatif de pitch rembourré ajouté au contrôle R3 existant. Cause de la capture uniforme non établie : reçus Linux bornés sélection cache/chemin brut et variation des pixels avant upload. Validation CI/TestBench du nouveau couple à faire ; build PS5 gelé.


### 2026-12-05 — P0 NS2 : divergence de sélection du compilateur graphique Linux/PS5

- Moteur `593b25ae1926fcf761c9f6b29100382a3503a25a`, vendor `b09fbad59bbfbdea1c752f7e47803f36d7f7d8fa` : TestBench [47451457904-5](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-5.md). NCES et Cave Story terminent, mais captures uniformes. Les huit premiers relevés NCES utilisent TextureCache, les huit Cave Story utilisent le chemin brut avec mémoire mappée et pixels uniformes. Les deux ont width=stride=1920, height=1080 ; le pitch corrigé n'explique pas cette observation. 2048 a cinq relevés bruts non uniformes.
- Le graphe Linux sélectionne `vk_pipeline_cache.cpp` et excluait le frontend Ampere ; le vrai PS5 utilise `vk_pipeline_cache_cost.cpp` et la capture native vérifiée. Le nouveau candidat vendor `35f7aa82e1b2ade359cbc8a45ddf90aa383a9700` réutilise sur Linux la capture GMMU et le cache de traduction par ticket graphique, puis le constructeur Vulkan portable pour les étapes graphiques classiques. Aucun flag PS5 artificiel, pas de nouveau chemin de build PS5, Task/Mesh et compute natifs non qualifiés sur Linux. Pas de repli Maxwell après acquisition d'un ticket natif, pas de sérialisation des shaders Ampere dans le cache NS1. Les captures restent rouges jusqu'à nouvelle qualification ; ne pas assimiler cette divergence hôte à une cause prouvée du défaut console.


### 2026-12-05 — P0 NS2 : commandes C797 de dessin combiné absentes

- Moteur `67016641499f329a5e53e877c6033548fd73bf7a`, vendor `35f7aa82e1b2ade359cbc8a45ddf90aa383a9700` : TestBench [47451457904-6](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-6.md), 1528 unités liées. NCES/Cave Story terminent, 379/268 VI2 acceptées, 365/268 swapchain, 364/267 restitutions disponibles, huit captures uniformes chacun. Aucun rejet Ampere explicite. Le témoin NS1 reste vert.
- OunceVK `f5afcd2` `nvk_cmd_draw.c` : `nvk_mme_build_draw_loop` et `nvk_mme_build_draw_indexed_loop` utilisent les registres combinés Turing/Ampere `0x260..0x274` (NVIDIA clc797.h). Ces registres sont du padding dans le modèle Maxwell Encore ; aucun déclencheur du DrawManager n'était sélectionné. Le vendor `237ce8ca3deed21c4ca58ea1c6ea339ef5437f64` route les deux méthodes de fin (0x9b/0x9d en mots) vers DrawIndex/DrawArray pour les écritures C797 directes et MME. Champs de topologie, instances, bases et modes bornés ; modes de continuation et split non implémentés rejetés explicitement, NS1 inchangé. La présence de cette divergence ne prouve pas encore la fréquence des méthodes dans le corpus ni une image PS5. Qualification intégrée à réaliser, build PS5 gelé.


### 2026-12-05 — P0 NS2 : adresse absolue des programmes graphiques C797

- Moteur `a933b1421820c3a4a55b3eb0bb3f9f192b192e35`, vendor `237ce8ca3deed21c4ca58ea1c6ea339ef5437f64` : TestBench [47451457904-7](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-7.md), ELF Linux 1528 unités. 375/255 VI2 acceptées, 361/255 swapchain, 360/254 restitutions disponibles. NCES/Cave Story terminent mais huit captures uniformes chacun. Nouveaux reçus limités à huit par application : `stage=0 status=2 offset=0x0`, soit VertexB / NativeCaptureStatus::Unmapped au niveau du SPH. Le dessin C797 atteint maintenant la capture.
- OunceVK `f5afcd2`, `nvk_cmd_draw.c` et `nvk_shader.c` : à partir de Volta, SET_PROGRAM_REGION n'est plus programmé ; les adresses de SPH sont écrites dans SET_PIPELINE_PROGRAM_ADDRESS_A/B (NVIDIA C797 0x2014/0x2018 + 0x40*stage, 40 bits). Le modèle Encore les conserve dans Pipeline::reserved[0/1] mais lisait encore la base et l'offset Maxwell pour tous les shaders natifs exécutables. Le vendor candidat `463191853ec95941d852dbcdc4dc7c875ada216f` corrige la capture de clé, la construction d'environnement (adresse absolue, offset zéro) et la revalidation après compilation dans les propriétaires Linux et PS5. La référence Mesh primitive-header utilise le même décodage. NS1 et les contrôles d'identité/cache sont conservés. Le mapping correct dans les NRO du corpus reste à vérifier ; build PS5 gelé.


### 2026-12-05 — P0 NS2 : premier échec de lowering fragment et durée de vie du pipeline portable

- Moteur `2057a78e69e267efc685dee2e0d851027767c650`, vendor `463191853ec95941d852dbcdc4dc7c875ada216f` : [TestBench 47451457904-8](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-8.md), 1528 unités liées, 2048 NS1 vert. NCES termine avec 379 VI2, 366 swapchain, 365 restitutions et huit captures uniformes ; huit rejets fragment `stage=4 status=6 offset=0x1e0` remplacent le rejet VertexB Unmapped. Cave Story TIMEOUT (30 s), reproduction séparée arrêt des traces entre renderer_composite_enter et renderer_applet_capture_return ; GDB n'a pas fourni de pile arrêtée. Cause de ce TIMEOUT non prouvée.
- Vendor candidat `91854c3e7ae2f5abc14ec9466f699a1a86b3d802` : le constructeur portable GraphicsPipeline programme un worker capturant `this`, mais son destructeur ne le rejoint pas ; la revalidation native peut détruire le candidat avant la fin du worker. Le chemin froid NS2 Linux construit donc le pipeline de manière synchrone avant replay. Le propriétaire PS5 possède déjà une attente de destruction ; NS1 et PS5 inchangés sur ce point. Le warning de capture existant (huit maximum) transporte les mots de l'instruction déjà capturée uniquement en cas d'échec précis de lowering, sans relecture GMMU. L'objectif est de distinguer opcode/format non supporté et échec de revalidation ; pas de correction d'opcode conjecturale. Qualification à réaliser, build PS5 gelé.


### 2026-12-05 — P0 NS2 : F2F.F32.F16 refusé dans le fragment NCES

- Moteur `9ba9a2b2bb49b95b019b7e74942207e97a52e998`, vendor `91854c3e7ae2f5abc14ec9466f699a1a86b3d802` : [TestBench 47451457904-9](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47451457904-9.md), 1528 unités liées, 2048 NS1 vert. NCES image uniforme, huit rejets identiques `stage=4 status=6 offset=0x1e0 image=2 lower=4 bytes=944 word_valid=true words=00027304:00000002:00101000:000e0200`. Cave Story TIMEOUT persistant malgré la construction synchrone ; la durée de vie était un défaut indépendant, cause du blocage non établie.
- OunceVK `f5afcd2`, NAK `sm70_encode.rs` OpF2F (dst 75..77, src 84..86), et le propriétaire Maxwell `floating_point_conversion_floating_point.cpp` (dst 8..10, src 10..12, selector 41). Le lowerer Encore n'acceptait que la forme F16.F32 ; le vendor candidat `0b8e5c80ae905abb191fb6e193260c643cc3f087` admet la forme GPR canonique inverse F32.F16 sans FTZ ni sélecteur haut. Pas de constante par titre, pas de MOV simulant une conversion. Tests du bridge existant enrichis (instruction observée, variations prédicat/GPR et refus), non encore exécutés. Build PS5 gelé.


### 2026-12-05 — P0 NS2 : poll VI2 et contention de la file producteur

- Moteur `608995dc0079faada5f4306dfc4d744059c454e2`, vendor `0b8e5c80ae905abb191fb6e193260c643cc3f087`, [TestBench 47478612586-1](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47478612586-1.md) : 1528 unités Linux liées, 2048 vert ; NCES et Cave Story TIMEOUT. Les quatre flux normaux/rejoués présentent une seule file VI2 acceptée, huit observations release_pending, aucun surface_compose_enter ni nouveau vsync_timer_signal après la file. Le débogueur séparé ne fournit toujours aucun état arrêté : cause exacte du blocage non prouvée. Les traces ne montrent pas d'attache syncpt partagée cmd204 ; ne pas assimiler le polling GSV à une cause observée.
- Prolongement ciblé de la réparation CoreTiming du 02/12 : le callback NativeVi2Release acquiert le mutex du service sans attendre, mais DetachNextBuffer acquiert ensuite inconditionnellement le mutex producteur et attend l'allocation. Le candidat vendor `305782757c755b8408ed4d31c7d0dfe519b570b6` ne permet plus ces deux attentes dans le poll périodique ; il conserve les slots et fences sur WouldBlock, le retry existant réessaie. Les appels IPC ordinaires gardent leur comportement. Le témoin existant extrait la méthode C++ réelle et couvre contention, allocation et reprise ; le test du callback vérifie le mode demandé. Lien avec le TIMEOUT plausible, non démontré. Aucun nouveau journal runtime, build PS5 gelé.


### 2026-12-05 — P0 NS2 : transfert du verrou de retraite après publication invitée

- Couple `1fd9548ab20599824767ab8492fa745fd701c48e` / `305782757c755b8408ed4d31c7d0dfe519b570b6`, [TestBench 47478612586-2](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47478612586-2.md) : 1528 unités liées, 2048 et IPC PASS ; NCES et Cave Story TIMEOUT après le correctif de poll VI2 seul. Dernière cible réservée 6, dernière lecture 2/2 (observations indépendantes, pas une preuve de retraite bloquée à 2). Pas de pile GDB exploitable.
- Défaut de contrat : `SignalNativeSyncPoint` retenait le garde de la file de retraite pendant `IncrementGuest`, lequel exécute des callbacks synchrones de composition. Lichii [#2729](https://github.com/zortos293/Lichii/pull/2729) distingue la publication et les callbacks du garde Host1x ; le garde externe doit lui aussi être relâché après publication et avant callbacks. Vendor `a7622d12e6d23fa8586b3420a4a56eabe9e6f3dd` : transfert explicite de ce garde, sans avance artificielle du compteur hôte ; même méthode dans le propriétaire PS5 `headless/fence_manager_ps5.h`, sélectionné par `headless/vulkan.cmake`, avec ABI Host1x sélectionnée par `headless/CMakeLists.txt`. Conserve intégralement le correctif concurrent VI2. Ajustement du témoin de signature Release(bool) qui causait trois CI rouges et extension des témoins Host1x/overlay existants. Qualification C++ et console non démontrées ; lien causal des TIMEOUT non établi. Aucun nouveau log runtime, build PS5 gelé.


### 2026-12-05 — P0 NS2 : identité des cibles hors écran Vulkan

- Couple `be816b26402b4fa395e6d7221210f20623626341` / `a7622d12e6d23fa8586b3420a4a56eabe9e6f3dd`, [TestBench 47478612586-3](https://github.com/niakw/Encore-TestBench/blob/main/reports/audit-47478612586-3.md) : 1528 unités liées, 2048 et IPC PASS ; NCES et Cave Story TIMEOUT. Dans les quatre flux bruts, un seul (Cave Story sous GDB) atteint renderer_composite_enter, sans retour applet ; les autres restent avant composition. La cause exacte demeure inconnue. Les cinq CI vendor sont vertes ; trois CI moteur échouent sur deux extracteurs ambiguës et une réception historique SHA Host1x. Correction des extracteurs (propriétaire GPU Vulkan actif) et inversion exacte du nouveau delta sur la seule copie historique, vérifiée octet pour octet.
- Défaut indépendant dans les deux propriétaires réellement compilés : Frame applet sans initialisation de l'étendue, screenshot Frame f{} sans dimensions, DrawToFrame traite ces images de capture comme des slots WSI ; l'overlay PS5 compare en plus leur format au swapchain. Le candidat vendor `9d0694881bf425afa384c48416a79df1fa4ad268` et l'overlay moteur R08 donnent un rôle Capture explicite, renseignent les dimensions et formats, publient la capture applet complète et évitent le drain de remplacement lors de la toute première création du pass (aucun propriétaire ancien). Toutes les attentes de remplacement de ressources existantes et de readback restent. Témoin F07 existant étendu pour capture et format WSI divergent. Lichii et Eglantine conservent une méthode de capture analogue ; pas de backport aveugle. Cause du TIMEOUT non démontrée, qualification hôte/console non exécutée. Build PS5 gelé.
