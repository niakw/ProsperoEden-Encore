# Eden Encore — suivi maître F07 et exploitation PS5

> **17/12 — qualification réelle, tentative 3 : trois NS2 passent les rejets GPFIFO et SEM_EXECUTE, mais 0/5 jeux certifiés.** [Artefact brut #17128921327](https://github.com/niakw/Encore-TestBench/actions/runs/50066092425/attempts/3), moteur 51df43eb / vendor 91107c01, arbre actif 16ce1f00. NCES, Cave Story et Ring Racers : respectivement 21, 22 et 171 présentations Vulkan avec autant de restitutions VI2, sans nouveau rejet 0x7/adresse non mappée ; timeout ensuite. NCES : readback source 4652 pixels différents, occlusion positive, pas de capture finale. Cave Story : pas de capture finale. Ring Racers : readback final noir, rejet fragment à 0xe0, instruction `00037b06:00800100:00201400:000e4200`, I2F.F32.S32 R3,c[2][4]. Les trois publient des états Npad non neutres, sans preuve de consommation gameplay ; snapshot final sans syncpoint en attente capturé, donc ne pas attribuer le blocage restant au GPU/VI2 sans nouvelle preuve. Quake atteint core_shutdown/core_destroyed/HEADLESS_COMPLETE, Pixel Wheels bloque encore à la fermeture ; oracle gameplay non satisfait. [Vendor 934e9ad9](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/934e9ad94054c8f75172a429a6407dd2b3957145) implémente la forme CBUF directe 32 bits b06 dans le lowerer actif, sign/round/predicate et banques préservés, offsets/modificateurs non reconnus refusés. Comparaison Lichii nx2 lowerer e1c4a29d, Eglantine 99b63a46 (forme manquante), NAK SM70 88f050e4 et SM50 c17a0ecd, Maxwell I2F_cbuf 9376e9ed. [Moteur 8fcdacde](https://github.com/niakw/ProsperoEden-Encore/commit/8fcdacde3cf7a62ca37fb108004095efc214e03e) épingle et étend le témoin scalaire existant avec instruction exacte et cas négatifs. Graphe FC27/P0 #50080409857 et SPIR-V/Vulkan hôte #50080409735 réussis (ce dernier n'est pas le rejeu de Ring Racers). Préflight scalaire encore en cours au relevé ; [tentative 4](https://github.com/niakw/Encore-TestBench/actions/runs/50066092425/attempts/4) démarrée après changement runtime, checkout/garde de sélection réussis. Fermeture Vulkan : écart upstream sur annulation précoce des producteurs, causalité non démontrée ; pas de changement de destruction concurrent au run. FC27 : exécutable autonome démarre, six captures privées toujours inaccessibles pour rejeu. DKB/Pokopia/MKW et FC27 PS5 non requalifiés. Build PS5 #50080409488 ignoré, gel maintenu.

> **17/12 — qualification réelle, tentative 2 : le rejet C76F 0x7 est franchi par les trois invités NS2.** [Artefact brut #17125723211, run #50066092425](https://github.com/niakw/Encore-TestBench/actions/runs/50066092425) : couple exécuté dcd57f52 / 23cadd0e, arbre actif dd46ba21. NCES, Cave Story et Ring Racers échouent désormais sur `Ampere SEM_EXECUTE: invalid/unmapped GPU address`, et non sur la méthode inconnue 0x7. Les trois annoncent une aperture Host1x à 0xc000000000, stride 4096, 288 compteurs. NCES a un readback interne pré-VI2 1920x1080 avec 4652 pixels différents ; aucune image finale ni gameplay démontrés. Le numéro d'adresse du rejet manque dans cet artefact, donc le lien causal avec l'aperture reste à confirmer. [Vendor 91107c01](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/91107c013034a2004e58ab8181427674de5b8832) : le Puller actif distingue l'aperture virtuelle en lecture seule du GMMU RAM, attend les compteurs Host1x effectivement retirés et les releases VI2, conserve l'identité du canal et l'époque de réservation ; refuse les écritures, padding et compteurs non réservés. Le propriétaire NVDRV/Host1x publie ces époques aux transitions réelles. Le reçu fatal existant inclut désormais adresse, méthode, contrôle, base et stride si l'adresse reste invalide. NS1 et sémaphores RAM inchangés. [Moteur 51df43eb](https://github.com/niakw/ProsperoEden-Encore/commit/51df43eb0010a0253d3b80518ff2be9a4a261184) épingle ce vendor, adapte les témoins exécutables du propriétaire et vérifie les compteurs Host1x réels. 7/7 workflows vendor verts ; 14/16 workflows moteur hôte verts au relevé, Core Fast Gate et préflight encore actifs, build PS5 ignoré. [Tentative 3](https://github.com/niakw/Encore-TestBench/actions/runs/50066092425) : sources/composants réussis, runtime cinq jeux encore actif au relevé. Quake et Pixel Wheels (tentative 2) ont respectivement 460 et 586 callbacks après environ 10 s, puis timeout 105 s après la demande d'arrêt ; pas de `core_shutdown`, pas de backtrace utilisateur précise, donc aucune modification hasardeuse de la destruction GPU. DKB/Pokopia : causalité console non confirmée ; MKW ouvert. FC27 : rejeu toujours bloqué par accès refusé aux octets des six captures privées déjà fournies ; aucun nouveau verdict shader. Gel PS5 maintenu, aucun jeu nouvellement certifié.

> **17/12 — qualification réelle C76F #50066092425 : trois invités NS2 reproduisent le même arrêt GPU.** L'artefact brut de la [tentative 1](https://github.com/niakw/Encore-TestBench/actions/runs/50066092425) (moteur 5e1b251f, vendor c5f4a66f) donne `Native GPFIFO puller method unsupported: method=0x7 sub=6` pour NCES, Cave Story et Ring Racers, après activation du refus identique sur Linux/PS5. Argument de méthode absent des reçus. Contrat [NVIDIA C76F](https://github.com/NVIDIA/open-gpu-doc/blob/master/classes/host/clc76f.h), Lichii nx2 Puller blob 742cd193 et EglantinePS5 Puller blob 3349deab : SEMAPHORED est un déclencheur valide, distinct de SEM_EXECUTE. Le [vendor 23cadd0e](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/23cadd0e37ba1c1133327026cc96ae5bc0b1deca) réutilise le propriétaire cohérent existant pour égalité, GEQ circulaire, AND et release 4 octets, en lisant les registres 4/5/6 sans modifier la banque 0x17..0x19 ; réduction et release 16 octets restent refusés. NS1 conserve son chemin. [Moteur dcd57f52](https://github.com/niakw/ProsperoEden-Encore/commit/dcd57f520549538a4501006c0dcf1259e933e5df) épingle ce vendor, adapte l'oracle G20 au blob exact du propriétaire et étend le témoin Vulkan existant sans affaiblir les refus. [Vendor GCC/Clang #50070315490](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/50070315490) : les quatre configurations Linux/PS5 du dispatch compilé sont vertes ; [graphe P0/FC27 #50070508374](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50070508374) vert. Tentative 2 du TestBench acceptée sur le nouveau couple (SHA exécuté à confirmer par reçu). Quake : 2/3 images distinctes, 593 callbacks après 10,18 s, menu solo ; Pixel Wheels : 1/3, 598 callbacks après 10,13 s, menu de sélection puis timeout d'arrêt à 105 s après `game_capture_shutdown PASS`. Ni progression jouable ni cause du blocage d'arrêt NS1 établies. Les trois NS2 gratuits ont une cause de rejet commune avérée ; DKB/Pokopia console ont la même famille d'erreurs mais leur numéro de méthode n'était pas disponible, donc aucune causalité exacte ni réparation PS5 démontrée. MKW reste ouvert. [Compilateur Maxwell autonome #50066339118](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50066339118) construit et exécutable ; le rejeu FC27 reste bloqué par l'accès aux octets des six captures privées dans les anciennes pièces jointes (matérialisation refusée), non par un nouveau résultat du compilateur. Build PS5 #50070508271 ignoré ; gel maintenu.

> **17/12 — qualification console `c2a76472` #50018029637 échouée : 0/4 jeux rétablis.** L'archive utilisateur confirme le SHA exécuté. DKB (`040074A01BF12000`) et Pokopia (`0400A3A01EE4C000`) échouent à la deuxième soumission GPFIFO avec `Native GPFIFO puller method unsupported`, sans nouveau reçu de plafond MME. ELF exact SHA-256 `91c274c56c5992628dce7d2cf178ebb4010dc619a26dcac20e7e6d9e4535578a` : `GPUThread::ThreadManager::PushCommand/SubmitList` remonte une exception jusqu'à `std::terminate` ; les autres frames de pile marquées ? ne sont pas toutes vérifiées. Contrat [NVIDIA C76F](https://github.com/NVIDIA/open-gpu-doc/blob/master/classes/host/clc76f.h) (blob a88e9c1b), Lichii Puller (blob 742cd193) et propriétaire actif : `SEM_EXECUTE` lit 0x17..0x19 mais le switch Encore les rejetait. [Vendor `3c2103e0`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/3c2103e0432ae1f39301fdaed524f484439abbf7) rétablit ces trois écritures d'état sur canaux natifs, garde les refus inconnus et ajoute uniquement l'identifiant de méthode au reçu fatal existant. [Gate C++ GCC/Clang UBSan #50059619225](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/50059619225) : `NS2_NATIVE_SEMAPHORE_HOST_DISPATCH_HOST_PASS compilers= 2 PS5_GAMEPLAY=NOT_TESTED`. Numéro de méthode du crash précédent absent : causalité précise non démontrée. MKW (`0400C3F00006E000`) cmd102=0 puis `Prepare Thread` PC=4 LR=0x84bb1ea4, appel BL depuis 0x84bb1ea0 vers 0x84d75c20, sans image invitée. FC27 (`0100C49025D3E000`) toujours fond noir/HUD ; six captures `ns1_failed_shader_*.bin` v21 dans l'archive utilisateur, quatre clés historiques plus deux nouvelles, trois codes fragment distincts. Chaque capture contient deux environnements et aucun type/format de texture lu : le rejeu peut reproduire le rejet IR mais les lectures après correction peuvent manquer. Logs FC27 : 10 échecs graphiques et 2 compute bindless recensés ; pas de restauration du rendu. Les shaders invités ne sont pas publiés. Aucun nouveau build PS5 ; aucun gain gameplay revendiqué.


> **17/12 — build PS5 #50010907432 rouge : compilation OpenGL QueryCacheLegacy, aucune erreur du moteur MME/FC27/MKW démontrée.** Le [journal brut natif](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50010907432) montre un seul échec de compilation dans le C++ actif renderer_opengl/gl_rasterizer.cpp:569: no member named IsRegionGpuModified in OpenGL::QueryCache. Le chemin Vulkan possède cette API, mais l'OpenGL QueryCacheLegacy non. Le build atteint les étapes finales de la compilation Ninja puis s'arrête sans ELF/installateur validé. Le [vendor 616e37a3](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/616e37a32ee1b41ee958e1e72f2325bf0339912f) ajoute dans le vrai propriétaire legacy un contrôle d'intersection des résultats Query encore en cache et des jobs d'écriture différée jusqu'à 16 octets, sous mutex ; il ne désactive pas la garde de cohérence GPFIFO et ne modifie pas le renderer Vulkan. Le moteur épingle désormais ce vendor. Les gates hôte précédents étaient verts ; **reprise native build-only ciblée avec cache de dépendances compilées**, sans publication automatique. Ne pas annoncer ELF, package, installation ou jouabilité avant leurs reçus effectifs.

> **17/12 — qualification PS5 ciblée sur le couple source vert, sans publication automatique.** Moteur 94c48926, gitlink vendor 0a7a9e22, TestBench 3fc06bfd vérifiés avant déclenchement : [préflight #50005999098](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50005999098), [Core Fast Gate #50005999138](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50005999138), [sécurité #50005999162](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50005999162) et [P0 réel #50005501060](https://github.com/niakw/Encore-TestBench/actions/runs/50005501060) **tous réussis sur hôte** ; aucun build PS5 simultané. Le dernier test console représentatif du 14/12 précédait **trois modifications fonctionnelles** maintenant intégrées : (1) MKW IGpuWorker 102 retournait 0x0000f401 (Busy) juste avant EDEN_APP_TERMINATE_RESULT ; le vendor actuel peut accepter une libération différée puis notifier seulement après retraite des références GPU ; (2) DKB/Pokopia macro 0xe18 PC=0x64 3/3 a depuis reçu l'ordre ALU0/ALU1 et la relecture CBUF → MME_DMA_READ validés par le vrai Puller::CallNative3D ; (3) FC27 NS1 a reçu les preuves de Phi neutres et les corrections de shader postérieures au dernier stade noir observé. **Ces correspondances motivent UN build natif de qualification, pas la promesse d'un jeu réparé.** La CI de build doit vérifier SDK/ABI, sources, vendor, ELF et packaging. Si le binaire est valide, tester de façon minimale : MKW retour de GSV102/entrée thread/GPFIFO/1re image ; DKB puis Pokopia sortie effective du macro 0xe18/1re image ; FC27 rendu du stade au-delà du HUD et absence de régression de fidélité. Éviter les essais longs tant que le premier jalon n'avance pas. Le build n'est **pas** une release et aucune installation, image ni jouabilité PS5 n'est encore établie.

> **17/12 — P0 NS2 Pokopia (`0400A3A01EE4C000`), Donkey Kong Bananza (`040074A01BF12000`) : cohérence CBUF → `MME_DMA_READ` dans une même macro TU104, C++ actif.** La comparaison fonctionnelle Lichii `Maxwell3D::ProcessCBMultiData` → mémoire GPU → DMA a révélé une divergence du staging Encore : les émissions CBUF étaient différées jusqu'à la validation globale, tandis que le DMA exécuté dans la macro pouvait relire l'ancienne valeur. Le [vendor `60cc5885`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/60cc58855b893f4cb171a6bcc6f462e5d0d34064) ajoute une vue temporaire des seuls octets CBUF écrits précédemment, appliquée uniquement aux lectures `MME_DMA_READ[_FIFOED]` : adresse/offset/taille invités vérifiés, dernier mot gagnant, mots non alignés, aucun `WriteBlock` invité avant commit et rollback DRAM inchangé en cas de rejet tardif. Le [témoin TU104 compilé #49953415218](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49953415218) est **vert GCC/Clang UBSan**, avec lecture après émission, chevauchements, fin de CBUF, adresse débordante, rejet après DMA, macro longue et mutants historiques. Le gitlink moteur cible le [vendor `0a7a9e22`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/0a7a9e22ca128e29b74cf9392d194f995324045a), dont le seul delta après ce correctif réancre le témoin de propriété de CodeBank sur la classe `NativeAmpereMacroState` (assertions intactes). **Aucune macro propriétaire `0xe18` des deux jeux n'a été exécutée dans ce banc ; suppression du crash `PC=0x64`, première image et gameplay PS5 non prouvés.** MKW (`0400C3F00006E000`) et FC27 NS1 restent ouverts ; build natif PS5 gelé.

> **16/12 — P1 FC27 NS1 : nouveaux retours Phi idempotents prouvés en C++ actif, provenance des alias durcie.** Le [vendor `b2bf8c32`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/b2bf8c32e7b0470458bfa0ba8146368bd83ada31) admet uniquement les backedges `Phi & Phi`, `Phi | Phi`, `min(Phi,Phi)` et `max(Phi,Phi)`, y compris avec deux alias `Identity/ConditionRef` qui remontent **tous deux au même Phi**. Une source distincte, un retour changeant ou une chaîne d'alias non résolue restent refusés. Le même patch interdit de confondre deux racines d'alias `nullptr` après épuisement de la limite de profondeur dans le `SelectU32` à graine conservée. Les tests exécutent le helper réel extrait du compilateur : [Phi/Select #49920137130](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49920137130) et [Phi effective-mask #49920137279](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49920137279), **verts GCC/Clang, -O0/-O2, UBSan et mutants négatifs**. Les premiers échecs du graphe historique étaient des témoins de provenance, non un crash runtime : [`a602ec16`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/a602ec16bca927937a36bee1d381386c540453f2) restaure **exactement** le blob précédent dans la seule copie d'audit, et [`d3f48666`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/d3f4866694a0dc4552626e5cad5ed0dfc4b211dc) extrait les cas AND32 depuis le véritable `TryGetConstBuffer` au lieu du nouveau switch Phi ; aucune ancienne assertion ni aucun reçu SHA affaibli. Le [graphe de textures #49920859454](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49920859454) est **vert**, notamment tables dynamiques, provenance zéro, CBUF large, XMAD, attributs et Phi. Gitlink moteur épinglé à `d3f48666`. **Les quatre shaders FC27 rejetés sur PS5 le 14/12 n'ont toujours pas été rejoués : aucune restauration de l'image invitée, des maillots ou des 30 FPS démontrée.** Gel du build PS5 maintenu ; nouvelle qualification du couple moteur/vendor sur hôte uniquement.

> **16/12 — P1 FC27 NS1 : essai de repli AND32 CBUF 1 annulé pour sûreté de la provenance.** La comparaison novembre → décembre avait isolé un chemin de rejet : l'intersection symbolique de deux branches `BitwiseAnd32` pouvait déclencher `Cyclic bindless handle expression` avant la tentative de masque CBUF 1. L'essai de correctif runtime [vendor `ee590f19`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/ee590f19b0c09eb9da2f9847cafdb0a2d8a8a6cb) passait le [témoin C++ GCC/Clang #49900862459](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49900862459), ainsi que les recettes vendor. **Mais la comparaison fonctionnelle des propriétaires actifs Lichii (`texture_pass.cpp`, SHA de source `d91cb9a3`) et EglantinePS5 (`texture_pass.cpp`, blob `fb6134a9`) révèle le risque causal : une lecture CBUF banque 1 égale à zéro pendant la traduction peut être transitoire et ne pas prouver que le handle est nul lorsque le GPU consomme ensuite le shader.** Lichii le documente explicitement dans son traitement `BitwiseAnd32`. L'essai étendait l'accès au repli zéro existant sans prouver que le masque était invariant. Pour préserver la fidélité des handles et les protections du runtime, le [vendor `59c8aef1`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/59c8aef1606ba03e98c94ff428b69add42eae1a8) **restaure octet pour octet les trois fichiers C++/témoins au vendor `887f9601`** ; le moteur épingle désormais `59c8aef1`. Les travaux de preuve sont conservés dans l'historique, **le correctif `ee590f19` n'est pas actif et aucun gain FC27 n'est revendiqué**. Aucun retour de l'ancien BFS arbitraire, aucun programme invité des quatre clés rejetées rejoué ; build PS5 gelé. Une nouvelle modification nécessitera une preuve de constance du masque ou la restitution complète d'un handle dynamique au runtime, plus une vérification concrète des shaders FC27.

> **16/12 — P1 FC27 NS1 : SelectU32 de deux alias neutres du même Phi corrigé dans le compilateur actif, sans validation console.** `IsUnchangedPhiBackedge` traitait `Select(c, Phi, Phi)` comme invariant, mais refusait `Select(c, Identity(Phi), ConditionRef(Phi))` : les deux bras portent le **même handle pour toutes les conditions**, malgré deux références SSA distinctes. Le [vendor C++ `c958dc38`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/c958dc38a76041ae20ce4bdfd8083d66318e4df0) utilise l'alias walker borné déjà sélectionné et exige que **chaque** bras remonte exactement au Phi ; bras arithmétiques, origines distinctes et cycles restent rejetés. Le [témoin sélectionné #49894602514](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49894602514) est **vert GCC/Clang, O0/O2, UBSan**, avec ancien comportement mutant détecté. La stricte recette de shader historique reconstruit uniquement les SHAs prédécesseurs exacts (vendor [`f90af32`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/f90af32bf573dfb66e765d021bda0c6aa5865b96)) et inverse de la branche QueryCache PS5 dans la seule copie d'audit ([`887f960`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/887f96012c8c4261d5656416e4623f1debff3f92)); [chaîne FC27 textures/dynamique, BFS et NS1 #49895567932](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49895567932) **verte**. **Ce n'est pas une preuve que les quatre shaders FC27 rejetés du 14/12 ont exactement cette forme : pas de rejeu des fichiers invités, aucune première image, maillot, fluidité ou restauration PS5 revendiquée.** L'ancien BFS ambigu n'a pas été réactivé ; PS5 build toujours gelé. Gitlink moteur cible le vendor `887f960`.


> **16/12 — FC27 NS1 : CBUF secondaire éliminé par un décalage de handle, code actif corrigé et gitlink synchronisé.** Le propriétaire sélectionné `encore-active/eden/src/shader_recompiler/ir_opt/texture_pass.cpp` exécutait `AppendTextureHandleShift` sans éliminer le second mot d'un descripteur quand tous ses bits devenaient morts après le décalage. Cela pouvait laisser deux expressions équivalentes avec des identités CBUF différentes et les faire rejeter par `Distinct bindless handle phi arms`. Le [vendor `f09d261e`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/f09d261ee5c5d66342b98a9dc07ace5e48fe592b) réutilise `ShiftExactHandle` (pruning existant), sans abandonner les bits invités ni les sources CBUF encore vivantes. Le test C++ hôte GCC/Clang avec oracle de mots et mutant de l'ancien chemin est [vert #49832187213](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49832187213). La correction de l'extraction du témoin `027a9d67` puis l'inversion exact-blob en copie d'audit `c1c89c3b` rétablissent les [recettes historiques de textures #49832537284](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49832537284), [Maxwell 32-bit #49832537269](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49832537269), qualité et sécurité (verts). Le [moteur `0d72b758`](https://github.com/niakw/ProsperoEden-Encore/commit/0d72b75864b3c9ed9c97db466dcac6df8ce3e52b) épingle désormais ce vendor. La qualification intégrée du nouveau couple est lancée, **build PS5 explicitement ignoré**. Les dumps `.ash` des quatre clés historiques rejetées n'ont pas été rejoués dans cette validation et aucune image FC27/maillot/FPS/réparation sur console n'est démontrée. Priorité P1 non résolue.

> **15/12 — P1 FC27 : preuve d'invariance d'une boucle SSA Phi/Select dans le compilateur actif, sans garantie de correction des quatre shaders du jeu.** La source effectivement sélectionnée le 24/11 était `encore-active/eden-shader/src/shader_recompiler/ir_opt/texture_pass.cpp` (blob `4301e9db`) : sa BFS pouvait accepter un CBUF sans prouver l'identité des deux bras. Le C++ actuel conserve les refus des handles réellement dynamiques, mais le [correctif vendor `b626b713`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/b626b7136fd8d04319171fc3213dc349a008ed08) reconnaît maintenant l'égalité exacte `Phi(S, Select(c, Phi, S)) = S` uniquement pour une graine SSA indépendante, après vérification bornée qu'elle ne dépend d'aucun autre `Phi` ni `UndefU32`. Les autres bras, seeds cycliques et calculs de handle non prouvés restent rejetés ; aucun retour au CBUF arbitraire de novembre. [Le témoin C++ hôte GCC/Clang UBSan #49523911470](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49523911470) est **vert**, avec quatre compilations O0/O2, bras changeants refusés et mutants détectés. L'oracle de régression historique [`c3f81d96`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/c3f81d96c146890de139e479f078f7841d1e02f5) retire seulement le nouveau code en copie puis exige le **blob précédent exact** `063f82b6` ; [textures dynamiques #49524349292](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49524349292), [Maxwell #49524348881](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49524348881) et [qualité vendor #49524349068](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49524349068) sont verts. Le moteur sélectionne le vendor `c3f81d96`. **Aucun shader propriétaire FC27 n'a été rejoué sur ce nouveau code, aucune image ou fluidité PS5 n'est acquise ; les deux erreurs `Distinct bindless handle phi arms` et les deux `Cyclic bindless handle expression` restent à requalifier sur console.** Pas de build PS5 ; gel maintenu.

> **15/12 — P1 FC27 : capture bornée de l'environnement des shaders graphiques NS1 rejetés, sans correctif du rendu.** Les quatre pipelines `4d5558a10c565fd2`, `cd6cef75f146e50d`, `d9ec524406eb39f4`, `44c476ac4feee0c0` ont réussi sur PS5 les 20/24/25 novembre et échoué le 14 décembre en IR (`Distinct bindless handle phi arms` / `Cyclic bindless handle expression`), avant SPIR-V. Les gardes `Phi` distincts (`c70225f6`, 06/12) et cycles (`550f5465`, 06/12) postdatent les sessions fonctionnelles mais ne doivent pas être supprimés : la BFS historique pouvait choisir un CBUF sans garantir le bon handle invité. Le vendor [`df562247`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/df5622479f266e99adf4e95d1b62a70bae09fbf2), corrigé par [`da1c6f84`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/da1c6f84ae23ff8f9d940d3fe98b9b71ecc92bc3) et le témoin historique strict [`d339710d`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/d339710d5aed3e279d7aa5e92cab775077171b12), réutilise `GenericEnvironment::Serialize` pour un fichier séparé par pipeline en échec, uniquement sur journalisation GPU détaillée, première tranche de 16 échecs, sans toucher à `vulkan.bin`, au compilateur, aux descripteurs ou au chemin console silencieux. Le fichier est refusé pour instructions non cachées, écrasement ou taille finale >16 Mio ; capture des seules données déjà lues, potentiellement **incomplète si l'IR échoue avant certaines lectures CBUF/TIC**. [Témoin C++ hôte GCC/Clang UBSan #49510124746](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49510124746) vert ; au HEAD `d339710d`, les quatre workflows vendor de textures, Maxwell, qualité et sécurité sont **verts**. Ce vendor était sélectionné par le gitlink précédent, avant l'intégration du correctif Phi/Select ci-dessus. **Aucun rejeu autonome des quatre shaders, aucun build PS5, aucun résultat d'image ni de FPS nouveau** ; gel du build maintenu. Une validation console future ne sera justifiée que par une décision P0/P1 avec gain probable, et ne devra pas confondre diagnostic disponible et correction de jouabilité.


> **15/12 — P1 FC27 : régression démontrée par les quatre mêmes clés graphiques sur PS5.** Dans le journal matériel du 24/11, moteur `ee5d6d57d7d433b8406d1411d348ca60d304e2eb`, vendor `d634b381d85dae30492dd6291fc4e6e96143f363`, les clés `4d5558a10c565fd2`, `cd6cef75f146e50d`, `d9ec524406eb39f4`, `44c476ac4feee0c0` ont chacune `EDEN_VULKAN_SHADER_MISS kind=graphics retry=0 success=1`. Le 14/12, moteur `edb5f0b02bcd65c9c1db601ad478415e0de076bb`, vendor `c851904a39b9de46fc2fffbae5220db1bbfb2880`, les mêmes quatre clés ont `success=0` : les deux premières `Distinct bindless handle phi arms`, les deux autres `Cyclic bindless handle expression`. Le lecteur `shader_environment.cpp` a le **même blob** historique et courant `2ed48cbbcc9b1c5ee963c78410a6e5caeeafaab1` ; le hachage `GraphicsPipelineCacheKey` reste `CityHash64` sur la clé. Cette correspondance est une preuve de régression de traduction, pas une preuve d'identité byte-for-byte de tous les octets invités ni d'un unique commit fautif. Le 24/11 avait un cache d'environnement présent (7 705 376 octets) et 128 préchauffages valides ; le 14/12 avait un cache vide, donc **pas de comparaison A/B contrôlée du warmup**. Les corrections NS1 du 15/12 ne sont pas exécutées dans la capture du 14/12.
>
> **Décision technique :** ne pas réactiver le BFS de novembre, qui pouvait sélectionner un CBUF sans reproduire une branche dynamique, et ne pas importer le `Phi` partiel de Lichii NS2. Le vendor [`547c25e5`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/547c25e5b6a68def2ab4cfa1aa040e7b299dbc1b), finalisé dans `f24fe016`, réutilise `Shader::Environment::Dump` pour enregistrer les `.ash` des **16 premiers échecs de traduction NS1 par cache** seulement si la journalisation GPU détaillée existante est active (ou si l'option historique de dump explicite l'est). Les erreurs supplémentaires ne génèrent aucun dump. Les méthodes de retour d'erreur, les décisions de pipeline et le chemin normal silencieux restent inchangés ; aucun raccourci de texture ni correctif de jouabilité n'est revendiqué. La trace `EDEN_VULKAN_FAILED_SHADER_STAGE` associe la clé de pipeline, le stage et le hash du shader au fichier `.ash`. Le [test moteur C++ source-extrait](https://github.com/niakw/ProsperoEden-Encore/blob/main/tools/check-ps5-f07-cold-stalls-host.py) couvre silence, budget 16, exclusion NS2 native et échecs secondaires ; CI de ce nouveau couple à qualifier. **Aucun nouveau build PS5, aucun nouveau shader invité exécuté, aucun stade restauré à ce stade.**



> **15/12 — P1 FC27 NS1 : CBUF annulé dans OR, tableau dynamique préservé.** Comparaison du contrat actif `texture_pass.cpp` avec le comportement de la révision FC27 de novembre : un mot CBUF dont le masque est nul pouvait rester un terme mémoire dans `CombineHandleOr`. Si sa table dynamique est indépendante de la vraie source, l'OR de ces termes échouait comme impossible ; s'ils partageaient un index, il pouvait aussi réduire le `count` de la table vivante avant la comparaison `Phi`. Le [correctif C++](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/a606253726d2581e7d0abffbc3564386009468e9) canonicalise uniquement les sources entièrement constantes AVANT de composer la paire, sans effacer une vraie dépendance CBUF ni modifier la sélection dynamique. Témoin extrait [GCC/Clang avec contre-exemples et mutant](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49483855736) **vert** ; le terme nul n'impose plus sa limite `count=1` à la table `count=32`, alors qu'une seconde source dynamique indépendante reste refusée. Contrôles [textures et recettes historiques](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49483886676) et [Maxwell 32-bit](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49483886593) **verts** au vendor `bbce5c2`. [Inverse byte-exact](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/bbce5c230c1fd22c218ce3864f3be35bb78194f4) uniquement dans la copie d'audit pour préserver les reçus SHA antérieurs. Cette preuve ne rejoue **aucun des huit pipelines FC27 réels** vus sur console le 14/12 ; impact sur le stade noir et texture fidélité PS5 **inconnu** ; build PS5 toujours gelé.


> **15/12 — P1 FC27 NS1 : boucle Phi AND/OR idempotente derrière alias SSA, correctif C++ actif.** La comparaison du `texture_pass.cpp` d'Encore avec Lichii a isolé un chemin refusé sans preuve d'une sélection dynamique : `IsIdempotentMaskedPhiBackedge` traitait une mise à jour AND/OR fixe uniquement si le backedge et la graine contraints étaient des opérateurs directs du Phi. Un `Identity` ou `ConditionRef` entre les deux faisait perdre la preuve et déclenchait une récursion rejetée comme `Cyclic bindless handle expression`. Vendor [correction](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/d36eb4524e06b01a90ef4d0fee5c57a3567b57a7) : dépliage strict des seuls alias neutres, maximum 16 niveaux et protection anti-cycle, graine et backedge tous deux revérifiés. Les branches changeantes restent refusées, aucun choix arbitraire de CBUF ni backport généralisé de `handle_programs`. [Témoin C++ sélectionné](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49482645368) : **vert** GCC/Clang, -O0/-O2, UBSan, mutation négative du contrat antérieur et contre-exemples de masques changeants. [Témoin FC27 texture/recettes historiques](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49482940288) : **vert**, après [inverse exact du seul nouveau delta](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/a8140e1e0a44a65e8b3980fde950a320dacfa5c4) dans la copie d'audit, restituant octet pour octet le blob prédécesseur `b18bdc0` sans modifier les anciennes assertions. Session console du 14/12 antérieure : 8 **clés de pipeline** rejetées (5 `Phi` distincts, 3 cycliques), 12 tentatives de traduction échouées, 6 753 abandons `no_pipeline` dans les 33 fenêtres relevées. Aucun shader invité brut des clés rejetées n'a été rejoué sur le nouveau code : **l'amélioration du stade noir FC27 sur PS5 n'est pas démontrée**. Build PS5 maintenu gelé.


> **15/12 — P1 FC27 : canonicalisation des handles constants Min/Max/AND intégrée au gitlink moteur.** Vendor [correctif C++](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/07ac89d98ecfc903c80bd51378d088267b3248eb) : dans texture_pass.cpp, Min/Max et l'intersection AND de deux expressions exactes utilisent un handle littéral si toutes les contributions CBUF sont prouvées mortes ; pas de substitution pour handles dynamiques. Témoin C++ avec mutants et vérifications GCC/Clang, Select, textures à sampler fixe, Maxwell 32 bits et contrôles qualité : workflows ciblés au même HEAD vendor tous verts le 15/12. Préflight moteur du précédent gitlink [vert](https://github.com/niakw/ProsperoEden-Encore/actions/runs/49447097135), nouveau préflight post-gitlink à qualifier ; CodeQL Swift vendor général encore actif au moment de l'intégration. Les expressions réellement dynamiques à branches distinctes nécessitent un contrat de type handle_programs (Lichii), sur la chaîne texture-pass → shader ABI → pipeline/rasterizer → lecture CBUF/SSBO. **Aucune réparation du noir FC27 sur PS5 prouvée**, PS5 build toujours gelé.



> **15/12 — P1 FC27 : Phi CBUF masqués, sous-classe effectivement corrigée.** Le runtime actif `ir_opt/texture_pass.cpp` rejetait deux expressions de texture de banques CBUF différentes même lorsque tous leurs bits variables étaient annulés ou rendus inobservables par des littéraux ; elles produisent pourtant le même handle pour toutes les données invitées. Le [correctif C++](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/ebd72311da60b58a7c498eb41c30f56a1c33e4bb) ne fusionne **que** les constantes prouvées et les canonise en handles littéraux au `Phi`/`SelectU32`, sans lecture de CBUF mort ; les sources encore dynamiques restent distinctes et refusées. [Témoin C++ sélectionné](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49446932542) **vert** sous GCC et Clang/UBSan, oracles de bits et mutations strictes réussies, après deux réparations du témoin (valeur forcée exacte et conservation du helper dans le mutant). Ceci n'est pas le portage des `handle_programs` de Lichii, nécessaires aux handles réellement dynamiques. La session FC27 du 14/12 (`no_pipeline`, rejet `Distinct bindless handle phi arms`) est antérieure ; aucune amélioration de stade, maillots, frametimes ni fluidité PS5 n'est encore démontrée. NS1 et NS2 préservés côté code ; build PS5 gelé.



> **15/12 — P0 NS2 MME C797 : readback des registres indirects (Pokopia `0400A3A01EE4C000`, Bananza `040074A01BF12000`).** La session console du 14/12 échouait dans les deux jeux sur le même appel TU104 `0xe18`, PC `0x64`, après 3/3 paramètres ; le binaire exécuté précède ce correctif. Comparaison horizontale avec Lichii `Maxwell3D::ProcessMacroBind`, `ProcessFirmwareCall4`, `ProcessCBMultiData` : leurs écritures de méthode modifient immédiatement, respectivement, le curseur de liaison, `shadow_scratch[0]` et l'offset CBUF. Le staging Encore différant `CallMethod`, une `MME_READ` ultérieure de ces registres voyait l'ancien état. [Correction C++ vendor](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/29df7ebeb62c310a8162fa3fbce06e4c6f9ccfee) : projection **dans la transaction locale**, effets GPU toujours publiés seulement après succès ; un rejet tardif conserve zéro commande committée. [Témoin C++ TU104 hôte](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49434213704) vert GCC/Clang UBSan : 4 scénarios de lecture indirecte, rejet tardif, boucles longues et mutant 64K. **La boucle `0xe18` des jeux n'a pas été rejouée : cause console et amélioration du démarrage non démontrées.** Préflight moteur G21 précédent [vert](https://github.com/niakw/ProsperoEden-Encore/actions/runs/49429389470). MKW worker 102 Busy et FC27 noir restent ouverts ; build natif PS5 gelé.


> **15/12 — P0 NS2 MKW (Title ID `0400C3F00006E000`) : refus inconditionnel du retrait GPU corrigé dans le propriétaire PS5.** Dans la session console du 14/12 (`stderr(20261214-230907).log`), la commande worker 102 retourne `0x0000f401` (Busy), avec zéro commande GPU invitée complétée et aucune image MKW. Le CMake PS5 sélectionne `gpu_gl_native.cpp` aussi pour Vulkan/RADV : sa `GPU::TryRetireNativeMappings` retournait toujours `false`, empêchant tout retrait mémoire nécessitant cette preuve. Le [correctif vendor](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/796a4d94b4193c8b2a4478b733b9699d59d05af1) reprend le contrat de fence de `gpu_vulkan.cpp` : frontière du worker, refus sur arrêt / worker récursif / canal natif en attente, `ReleaseFences(true)`, confirmation seulement après exécution du callback. Le [témoin C++ hôte ciblé](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/49426512522) est vert (Clang/GCC, ASan/UBSan, cas négatifs). La suppression du refus **dans le code** ne prouve ni la réussite de 102 sur PS5 (pins NVDRV et canaux encore bloquants possibles), ni la fin du chargement, ni la première image. Aucun build console, aucun progrès de gameplay ou de fidélité FC27 revendiqué. Pokopia (`0400A3A01EE4C000`) et Bananza (`040074A01BF12000`) restent bloqués sur MME `0xe18` ; le diagnostic de boucle n'est pas un correctif. Gel du build PS5 maintenu.

> **08/12 — P0 compilation runtime Linux et PS5 : type `Scheduler` incomplet (premier blocage confirmé).** Dans [TestBench 47967169546](https://github.com/niakw/Encore-TestBench/actions/runs/47967169546), compilation Linux `--runtime-only` arrêtée sur `present/layer.cpp` pendant l'inclusion de `vk_rasterizer.h → vk_buffer_cache.h` : erreurs C++ aux anciennes lignes 274/275, accès `scheduler.RequestOutsideRenderPassOperationContext()` et `scheduler.Record()` sur un `Scheduler` seulement déclaré. Vendor `dfe76f5a` ajoute l'include explicite de `vk_scheduler.h` avant la méthode inline `BarrierBeforeIndirectRead`, sans modifier les commandes, les barrières Vulkan ni le PS5 CMake. Les dépendances directes de `vk_scheduler.h` ont été contrôlées : pas de réinclusion cyclique de `vk_buffer_cache.h`. Gitlink moteur `fada3be5`. **Code corrigé ; recompilation Linux du nouveau couple non encore prouvée.** Le TestBench exécutait auparavant moteur/vendor anciens ; ne pas assimiler cet échec de compilation à un crash invité. Build natif PS5 toujours gelé.


> **08/12 — P0 GPU index indirect : refus des allocations tronquées (runtime actif).** Vendor `87ea1b7d`, `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h::UpdateIndexBuffer` : un draw indexé indirect fournit `firstIndex/indexCount` dans les commandes GPU, pas dans les registres CPU du draw. Quand la plage invitée déclarée dépassait `UINT32_MAX`, la mise en cache réduisait silencieusement l'étendue via `min(requested_size, UINT32_MAX)`, tandis que `ValidateIndexBinding` n'exigeait pas de borne via `index.count` sur les indirects. Refus désormais explicite de la plage entière sans publier de buffer partiel ; les dessins directs conservent leur ancienne admission/clamp avec validation du nombre d'indices. Témoin natif existant `check-native-wide-index-buffer-range-host.py` étendu à l'indirect >4 Gio et au refus sans `FindBuffer` ; moteur `591bdad8` + gitlink épinglé. Lichii NX2 `9ce14dac` et EglantinePS5 `75a552ff` utilisent encore un rétrécissement en `u32` de la plage d'index ; pas de backport. L'assemblage index physiquement fragmenté reste non pris en charge dans ce propriétaire ; ne pas le confondre avec le gather des commandes. Validation host en cours ; ni build PS5 (gel), ni première image, ni FPS/gameplay imputables à ce patch.

> **07/12 — P0 GPU : dépendance des uploads CPU des draws indirects.** Vendor `929f3b78` : la chaîne active `BindHostDrawIndirectBuffers → SynchronizeBuffer/UploadMemory → PostCopyBarrier → ConfigureDraw` pouvait publier les transferts CPU aux étapes shader sans dépendance de lecture `DRAW_INDIRECT` ; le prédicat précédent ne couvrait que les pages suivies comme *GPU-written*. Les propriétaires natif/portable `vk_graphics_pipeline_cost.cpp` et `vk_graphics_pipeline.cpp` conservent le drapeau d'upload jusqu'à la fin des liaisons et enregistrent une barrière DRAW_INDIRECT **seulement lorsqu'un indirect direct est présent et qu'un upload vient d'avoir lieu**. Les commandes fragmentées conservent leur barrière après gather (vendor `9ed1b097`), sans double dépendance systématique. Témoin moteur source-extrait et compilé ajouté à `check-native-indirect-draw-range-host.py` : direct chargé, pas d'upload, absence d'indirect et gather ; corrections des témoins wide-index / Kepler CBUF (`cc320140`) et du contraste avec le propriétaire différé (`75a7ca97`). Le reçu FC27 historique est inversé et scellé (vendor `392dd379`) sans changement de verdict. [CI FC27 ciblée vendor 47915668580](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/47915668580) **verte** ; les checks hôte du couple moteur `1ca34464` / vendor `392dd379` n'étaient pas tous terminés lors du bilan. Comparaison Lichii NX2 `9ce14dac` (dernier commit loader/launcher, pas correctif GPU), Eglantine `75a552ff` ; buffers d'index GMMU fragmentés distincts du gather de commandes et toujours sans solution prouvée. Aucun build PS5, aucun résultat de console ou de jeu imputé à ces changements ; gel PS5 maintenu.

> **07/12 — P0 GPU : gather indirect Vulkan et admission compute (runtime actif).** Vendor `9ed1b097` : le gather des commandes de draw indirect fragmentées enregistre désormais une dépendance TRANSFER-write → DRAW_INDIRECT-read *après* ses copies GPU, avant le render pass. Le PostCopyBarrier ordinaire n'atteignait pas cette étape et la barrière sur les owners directs pouvait précéder le gather. Propriétaire C++ partagé `buffer_cache_base.h`, appelé par les pipelines natif et portable ; témoin C++ de l'ordre gather → barrière et du refus sans publication intégré au moteur. Vendor `8dc52d10` : `DispatchComputeIndirect` natif/portable rejette aussi `Buffer::IsFallback()` malgré un handle non nul et une taille suffisante, avant `MarkUsage` et la soumission ; témoin C++ hôte enrichi. EglantinePS5 lit directement les handles compute indirect sans cette admission ; comparaison fonctionnelle effectuée, pas de backport. Lichii NX2 emprunte un autre lecteur de handles ; contrôle horizontal conservé. Reçus historiques de provenance FC27 réversibles sur vendor `a19478e6`, gitlink moteur `2765a021`. Workflow vendor FC27 ciblé [47912329297](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/47912329297) **vert sur l'ancêtre `d665068d`** ; les tests du couple final sont à qualifier, aucune validation console ni FPS/gameplay revendiquée. Le build PS5 demeure gelé. Les symptômes MKW/Donkey Kong Bananza avant première image et FC27 p95 ne sont pas déclarés résolus.

> **07/12 — P0 GPU : contrat physique de BufferCache.** Vendor `b5c416681379d8ccdd33060c4d05fdfb37ebf338` : `ObtainBuffer` et `MarkObtainedBufferWritten` ne vérifiaient que la traduction initiale ; OpenGL DMA notamment ne possédait pas la garde de continuité du chemin PS5. Le propriétaire partagé exige désormais une plage granulaire ou continue avant toute acquisition physique et toute publication de GPU dirty. Les spans fragmentés ou non mappés sont refusés sans allocation, synchronisation ou invalidation ; le fallback logiciel reste disponible. Lichii `d0d1d659` et Eglantine `75a552ff` traduisent aussi le premier PTE dans leur API homologue. Témoin C++ existant étendu aux trois post-ops, remappage et chemins valides. Ce correctif protège le futur gather ; il ne l'implémente pas. CI/console non validées à ce stade.

> **07/12 — P0 GPU : priorité des PTE 64 Kio réservées.** Vendor `2d92dd55c6e5e3ce4244f53ba59d814536ebf964` : `GpuToCpuAddress` et `IsGranularRange` retombaient sur d'anciennes PTE 4 Kio même si une PTE 64 Kio Reserved les masquait. `ReadBlock` et `WriteBlock` utilisent au contraire la priorité de la grande page (lecture zéro, écriture ignorée). Les chemins scalar/granular rejoignent cette sémantique : seules les grandes pages Unmapped permettent le fallback 4 Kio. Les mappings valides restent inchangés. Lichii et Eglantine partagent l'ancienne divergence. Le témoin GMMU exécute les deux méthodes réelles et vérifie aussi la granularité des grandes pages continues/non continues. Reçu inverse exact ; CI et console restent à valider.

> **07/12 — P0 GPU : admission des plages GMMU réservées.** Vendor `5a1d9d1f5315599f76091fabea2fefcaa1f0270f` : le propriétaire actif `MemoryManager::IsFullyMappedRange` rejetait les réservations 64 Kio mais acceptait les réservations 4 Kio. Or `MapSparse` crée des PTE Reserved sans backing et ReadBlock peut les lire comme des zéros. Les commandes fragmentées (compute indirect, DMA, QMD et GPFIFO) ne doivent pas confondre ces trous avec des pages réellement mappées. Correction du callback réservé 4 Kio ; aucune modification des lectures sparse ordinaires, des ABI ou des barrières. Lichii `d0d1d659` et EglantinePS5 `75a552ff` partagent l'ancienne asymétrie. Le témoin GMMU existant exécute désormais le prédicat réel avec pages mappées/réservées/absentes, priorité des grandes pages et VA 40/49 bits. Reçu de provenance inverse exact ; CI/console non validées à ce stade. Le gather GPU indirect et le scatter-back restent ouverts.

> **07/12 — qualification FC27 : chaîne de provenance Quads.** Vendor `0d73d93a17572ef3b2b42194269335b208e698d8` : le run [47858439910](https://github.com/niakw/Prospero.Eden-Encore-vendor/actions/runs/47858439910) échouait après deux témoins FC27 verts, sur le reçu mesh du rasterizer natif (blob `1adc4acd`). L'inverse exact du commit `a4665194` manquait : six TU/héritages de compute et rasterizer sont restaurés vers leurs prédécesseurs vérifiés octet par octet, avant les anciennes assertions. Aucun SHA attendu assoupli ; aucune modification C++ dans ce lot de qualification. CI complète non relancée manuellement.

> **07/12 — P0 GPU : dispatchs compute vides et publication des écritures.** Vendor `c69f09744aa02022ec72fb19d932b50c9bdcf331` : les propriétaires PS5, Vulkan portable et OpenGL écartent les dispatchs directs à axe nul avant Configure (y compris les commandes fragmentées ramenées en direct). Les vrais indirects restent soumis avec leurs arguments GPU, même si les dimensions QMD sont nulles. Configure appelle BindHostComputeBuffers et peut publier des écritures SSBO malgré l'absence de workgroups ; la garde évite cette publication. Comparaison Lichii `d0d1d659` et EglantinePS5 `75a552ff` ; garde propre à Encore, pas un backport. Témoin F07 étendu aux trois axes, gather CPU nul et vrai indirect QMD nul. Reçus réversibles ; compilation et console non exécutées dans cette reprise.

> **07/12 — P0 GPU : parité des transferts Vulkan vides.** Vendor `2dcb5fa20e821ca8667aa7eaca887b0c9b94e1f4` : le TU portable actif filtre les régions de taille nulle, conserve les deux barrières sur un lot vide explicitement synchronisé et ignore les fills vides, comme le propriétaire natif PS5. Les dépendances des copies précédemment intégrées sont conservées. Le témoin F07 réutilise les assertions C++ de filtrage pour le propriétaire portable à O0/O2 ; non exécuté dans cette reprise. Aucun changement de comportement PS5 revendiqué.

> **07/12 — P0 GPU : dépendances de transfert Vulkan.** Vendor `67e36f50c841cba00b29acee44da3a68769bae21` : le TU portable `vk_buffer_cache.cpp` conserve désormais les copies avec barrières explicites dans le flux ordonné et inclut les transferts suivants dans les dépendances post-copy, post-fill et post-gather. Le propriétaire natif `headless/vk_buffer_cache_shutdown_ps5.cpp` complète de même la dépendance post-fill (copy/post-copy déjà corrigés). Lichii `7e2908e8` et EglantinePS5 `75a552ff` confirment la portée transfer après copy ; extension au fill pour assurer le même contrat de publication. Témoin F07 existant étendu aux deux TU, non exécuté dans cette reprise. Aucun gather indirect GPU, scatter-back ou gain PS5 revendiqué.

> **07/12 — P0 GPU : admission des propriétaires de commandes indirectes.** Vendor `ae93841b3bdae5d1af204fe57a8f6c768c2e488a`, propriétaire partagé `buffer_cache.h` sélectionné aussi par le CMake PS5. Après les reprises d'allocation, UpdateGraphicsBuffers vérifie les propriétaires enregistrés de la commande et, si requis, du compteur via les getters existants (offset, identifiant, bornes et handle via LookupCPUBuffer). Un refus atteint la voie d'admission existante avant BindHostGeometryBuffers et les écritures SSBO/texel ; les dirty flags géométriques sont restaurés. Lichii et EglantinePS5 n'ont pas cette admission booléenne. Témoin existant étendu aux refus, retry, compteur optionnel, draw direct ; non exécuté dans cette reprise. Les commandes fragmentées restent refusées, la prise en charge complète reste ouverte.

> **07/12 — P0 GPU : admission des dimensions compute avant publication des ressources.** Vendor `672da835da5b51d0e28926662e645e4b5ee012b2`, propriétaires `vulkan_rasterizer.cpp` (PS5) et `vk_rasterizer.cpp` (portable). Le dispatch direct et le dispatch fragmenté ramené en direct vérifient les limites du périphérique avant la sélection/configuration du pipeline ; le véritable indirect conserve DoNothing, MarkUsage et ses barrières. Le témoin F07 extrait le nouveau bloc d'admission et couvre le dépassement direct/fragmenté, la limite exacte et l'indirect dont les dimensions QMD ne sont pas les arguments réels. Reçus de provenance réversibles vérifiés statiquement. Tests C++ non exécutés dans cette reprise ; ni scatter-back, ni admission transactionnelle globale, ni gain de gameplay PS5 démontrés.

> **02/12 — P0/P1 Vulkan : publication transactionnelle des render passes.** Vendor `16864aea1a54adc7954a5a322ce0ee12d2c4515c`, propriétaire actif `encore-active/eden/src/video_core/renderer_vulkan/vk_render_pass_cache.cpp`. Eden figé, Lichii `70161f39` et Eglantine `75a552ff` insèrent tous un handle vide avant `CreateRenderPass[2]` ; le wrapper Check peut lever une exception, laissant la clé en cache avec un handle nul. Correction locale : lookup sous le mutex existant, création RAII, insertion uniquement après succès, sans changement des descripteurs/MSAA ni de la synchronisation. Modèle local des deux chemins avec pilote simulé, Clang/GCC O0/O2 UBSan : 4/4 PASS (échecs répétés, retry, cache hit, deux clés) ; témoin pipeline existant étendu pour extraire les instructions du propriétaire. La présence de cette exception dans FC27/NS2 et son lien au gel de 4,15 s ne sont pas établis. CI du nouveau couple à qualifier, aucun build PS5 ni gain console revendiqué.

> **02/12 — qualification du delta WordManager** : les tests dédiés protection différée et course CPU-write/readback sont verts sur vendor `0d484375`. Les runs moteur 46971038014 et vendor 46971032644 échouaient tous deux sur la même comparaison historique `word_predecessor` dans `fc27_gpu_page_sibling_preservation_host.py:95`. Vendor `36296eb08ca7b7ed1ff2677dad7fc1ad68b0481d` (test-only) inverse explicitement les cinq transformations de la fusion en place, avec cardinalité contrôlée, puis les deux deltas historiques : reconstruction vérifiée octet pour octet du prédécesseur et du fichier Eden figé. Aucun assouplissement de l'assertion ni changement runtime. Nouvelle CI à qualifier ; pas de build ni résultat console.

> **02/12 — P1 FC27 : fusion en place des plages WordManager (runtime actif, qualification console ouverte).** Vendor `0d48437565b6b2d71b0f2a548e190dbe2b213cd8`, dérivé de `1634281e`. Le header sélectionné par `headless/CMakeLists.txt` (`EDEN_MAINTAINED_BUFFER_HOTPATH`) supprime le deuxième vecteur et son allocation dans `ApplyCollectedRanges`, adaptation ciblée de Lichii `5f6066b26b` ; même tri, mêmes plages contiguës, même publication synchrone +1 et déprotection différée -1, aucune modification du tracking GPU ou de l'epoch Unmap. Modèle local Clang/GCC O0/O2 UBSan : 4/4 PASS, 20 000 entrées par configuration. Le test vendor existant compile maintenant les deux fonctions de production extraites et vérifie aussi la publication différée ; CI de ce nouveau couple non encore attestée. Capture FC27 du 02/12 ci-dessous : attribution de la contention à ce sous-chemin et gain de frametime non démontrés. Aucun build PS5 demandé ; le gel pipeline de 4,15 s reste distinct et ouvert.

> **02/12 — P1 FC27 : BufferCache et gel pipeline, nouvelle preuve console (non clôturé).**
> Capture `heap(20261202-095612).log`, moteur `1f12f8ffebf02eaa2a0f10e91a13d5b7e5f99cce`, gitlink vendor `99747f5aa4ede3b3db971597ec0e616c560a9f1b` (arbre Git vérifié). 101 fenêtres appariées FRAME/PRESSURE, 14 695 images / 511,034 s, 28,755 FPS pondérés, minimum fenêtre 15,658, pire intervalle 4 338,432 ms, 34 intervalles >100 ms (15 >200, 7 >500). Pas de comparaison A/B à scène et cache identiques : cache shader invité initial vide (lignes 577–582).
>
> **BufferCache demeure P1** : 563 686 contentions et 16 361,300 ms cumulés contre TextureCache 1 581 / 39,398 ms (99,76 % du temps d'attente cache côté buffer). Les 8 fenêtres <25 FPS ont en moyenne 507,751 ms de cache wait, contre 131,024 ms sur les 78 fenêtres >=29,8 FPS. Frames 14011/14099 : 16,447/17,581 FPS, 32 953/23 980 contentions BufferCache, 1 315,977/953,179 ms ; texture = 0. Frame 14395 : 30,002 FPS malgré 35 014 contentions / 835,985 ms : le cumul multi-thread n'est ni une durée de frame ni une preuve de cause exclusive. Peak individuel buffer de la session 10,648 ms. Lignes 2459–2479, 2510–2514, 2541–2543.
>
> **Gel distinct** : frame 2302, pipeline graphique `2fbe3eba3c7fa525`, traduction shader 3,639 ms (ligne 983), attente disponibilité 4 152,287 ms dont acquisition mutex 0,001925 ms (ligne 1015), attente caches 19,312 ms (lignes 1035–1040). Le propriétaire natif `encore-active/eden/src/video_core/renderer_vulkan/vk_graphics_pipeline_cost.cpp` appelle déjà RunBuild avant l'attente de publication : ne pas réimplémenter le claim first-use ; distinguer exécution du builder, appel driver, render-pass et publication. Cause interne non encore attribuée.
>
> **Source contrôlée** : moteur `9a32f483d4412db9d62cce112a223bb6c72b970b`, vendor `fed59e659f37f204c3b57fa0f3c0d3185d7cb4b4`. CMake `headless/vulkan.cmake` stage `vulkan_rasterizer.cpp` et les `*_cost.cpp` canoniques, pas le shadow `vk_rasterizer.cpp`. Le delta vendor depuis la capture ne modifie aucun fichier BufferCache/rasterizer/pipeline dans la comparaison GitHub. OnCPUWrite conserve déjà les filtres monotones, les UNTRACK différés hors verrou et la publication protégée. Ne pas supprimer ces gardes ni différer les writebacks GPU. Priorité : localiser le détenteur du verrou à partir des traces déjà disponibles, réduire les acquisitions ou la durée des sections critiques sans perdre la cohérence ; séparément attribuer le gel pipeline. HUD/pause, textures, frametimes et input-to-present restent à valider sur PS5. Aucun correctif runtime ni nouveau build dans cette passe.
>
> **Campagne console du 26/11 — priorité FC27 requalifiée par mesures et docs constructeurs.**
> ### 🟢 2026-11-26 — Contrôle des mesures FC27 et des recommandations Vulkan/AMD/NVIDIA
>
> Capture de référence **antérieure aux nouveaux correctifs** : `heap(20261126-163140).log`, moteur `68122b0bf143dd0a73562796f48cfdee179f9576`, NS1 FC27. **121 fenêtres de ~5 s, 16 937 images, moyenne pondérée 27,89 FPS, minimum fenêtre 14,093 FPS, pire image 508,771 ms, 41 images >100 ms (15 >200 ms, 2 >500 ms).** Attentes cumulées des mutex invités `31 309,8 ms`, 1 086 559 contentions ; ces cumuls couvrent les threads et **ne sont pas des temps par image**.
>
> Comparaison des fenêtres : **24 fenêtres <25 FPS** → moyenne `cache_wait_ms=838` ms / 5 s et `cache_contended=27012` ; **80 fenêtres >=29,8 FPS** → `104,2` ms et `4329`. Le compteur de fences GPU est inférieur dans les fenêtres dégradées. Corrélation nette de contention CPU BufferCache/TextureCache, **cause exclusive non prouvée** ; `jit_ms=0` sur ces fenêtres ne prouve pas que le JIT n'intervient jamais.
>
> Sources propriétaires croisées : [Khronos Vulkan — Profiling](https://docs.vulkan.org/guide/latest/profiling.html) (bulles CPU/GPU, waits) et [CPU/GPU sync](https://docs.vulkan.org/samples/latest/samples/performance/wait_idle/README.html) (éviter waits globaux, fences par tâche) ; [AMD GPUOpen — Vulkan Barriers](https://gpuopen.com/learn/vulkan-barriers-explained/) (dépendances assez précises pour ne pas drainer inutilement la GPU) ; [NVIDIA — Vulkan Do's and Don'ts](https://developer.nvidia.com/blog/vulkan-dos-donts/) (préparer le travail sans attendre chaque soumission, principe transposable, pas de réglage matériel NVIDIA sur PS5). Le cache shader déjà admis dans les logs (`compute_records=148`, `graphics_records=696`, ~10,35 Mio) et le pipeline builder déjà placé en FIFO/RR ne justifient **pas** une nouvelle précompilation arbitraire.
>
> **Décision :** prioriser un raccourcissement des sections critiques des caches *dans les sources effectivement sélectionnées*, en conservant ordre de publication mémoire, cohérence des textures/HUD et protections CPU-write. Un microbench ou une CI verte ne prouve aucun gain de gameplay. Ne pas déclencher de build PS5 avant correction fonctionnelle et autorisation.
>

> **26/11 — correction P0/P1 du propriétaire GPU réellement sélectionné :** le profil PS5 impose Vulkan/RADV **et** le launcher OpenGL ; le sélecteur G21 compile donc `gpu_gl_native.cpp` et non `gpu_vulkan.cpp`. Vendor `93e3259c7aea3a88a7fd5f80cf706903fac6ccc9` : retraite FIFO bloquante des channels, registre protégé, pointeur initialisé, capture applet à propriétaire partagé, fast path sans mutex pour ticks vides avec drain borné conservé, fast path dirty GPU et horloge invitée NS2 réintégrés dans le propriétaire actif. Le teardown OpenGL conditionnel, Stop/clear/wake, ordre FIFO et parcours Maxwell NS1 sont préservés. Contrats hôtes et empreintes exactes actualisés ; CI, graphe Ninja PS5 complet et console non qualifiés. Aucun gain FPS ou démarrage revendiqué.

> **26/11 — P0 GPU, NS1/NS2 :** vendor `ad713526cb573d2051a945badfd3bea71b39565b`. Le retrait d'un channel via `RequestSyncOperation` pouvait être exécuté dans `TickWork` à la fin d'un draw, alors que Scheduler::Push/ResumePendingNative détenaient encore des verrous nécessaires à RetireChannel. Le correctif sélectionne une commande FIFO bloquante de retraite hors dispatch dans le worker natif ; le registre GPU::Impl est protégé par son propre mutex sans emboîter scheduler/renderer. Le sélecteur worker/headers CMake était sous EDEN_PS5_OPENGL, déplacé au niveau commun natif pour Vulkan ; qualification du graphe Ninja complet encore requise. Modèle local C++ O0/O2 ASan/UBSan : 10 000 conflits de verrou d'époque simulés, 20 000 draws suivis de 10 000 retraites FIFO correctes, par profil. Ce modèle n'exécute pas le scheduler ou renderer PS5 réel. P0 console ouvert, aucun build natif déclenché. Les corrections de reçus historiques préservent les blobs exacts et la base F07 littérale.

> **FC27 — 26/11, synchronisation GPU et durée de vie de capture :** vendor `4f9ea0c9e401ef3d025ed1676ac9a20a201455eb`, moteur `2863a4589818064273c9b4b504e82a6c6ff14855`. Le CMake sélectionne `encore-active/eden-core/src/video_core/gpu_vulkan.cpp`. Lichii (propriétaire `src/video_core/gpu.cpp`, blob `254bf54d61edd09797354bed6d94515c1d83fc1d`) confirme le fast path de `TickWork` par compteurs de requêtes et de complétions. Adaptation Encore : compteur publié seulement après insertion réussie, acquire sur lecture de complétion, conservation de l'ordre FIFO et du verrou RAII pendant les exceptions. La capture applet transmet désormais son résultat par propriétaire partagé au callback ; une attente annulée ne peut lire un vecteur en cours d'écriture. Fixture locale C++ O0/O2 ASan+UBSan : 1 000 000 ticks vides sans verrou, 50 000 callbacks FIFO avec producteur concurrent, capture normale, annulée et attente en exception ; callbacks retardés exécutés sans erreur de durée de vie. Fixture simulée, pas de GPU réel. Test hôte source-extrait étendu ; CI de la nouvelle paire en cours, QA vendor et CPU-write readback race verts, build PS5 ignoré. Les échecs historiques de provenance launcher restent à traiter ; aucune amélioration FPS ni résolution HUD/Pause/NS2 revendiquée sans console.

> **FC27 — 26/11, cohérence des plages de lecture CPU Vulkan :** le propriétaire actif `encore-active/eden-vulkan/vulkan_rasterizer.cpp` pouvait retourner une plage texture préemptive large après avoir interrogé BufferCache uniquement sur la lecture initiale (ou sa page). Les deux propriétaires mémoire natifs mémorisent cette plage et n'interrogent plus le GPU pour les lectures suivantes incluses. Le vendor `0fa6924891050f7cea9b196dff0a760ad154993d` contrôle désormais toute la plage effectivement retournée, sans emboîter les mutex, conserve l'absence de verrou pour les plages jamais enregistrées et déclenche le chemin FlushRegion déjà ordonné si un buffer contient des octets GPU plus récents. Lichii maintient également une coordination des plages de lecture et des read traps, avec une autre ABI ; pas de backport de son chemin NX2. Modèle C++ O0/O2 UBSan local (bitmap/cache simulés) : 10 000 faux résultats propres avant, 0 après, 10 000 cas réellement propres conservés par optimisation. Le test hôte existant compile la méthode active avec un cas de page voisine ; son résultat CI reste à confirmer. Vendor `6fff7df3b34d2aead3e7de86b1c5919b45c7f0f9` conserve le reçu historique de protection synchrone par inversion exacte du seul delta de lecture. Pas de build natif ni de preuve de correction du HUD en jeu. Les échecs CI historiques launcher/provenance restent distincts.

> **FC27 — 26/11, regroupement des copies de readback :** captures PS5 du 25/11, moteurs `8a71802b` (frame 6006, 89 images/5,005 s, 17,782 FPS, 40 109 contentions BufferCache / 961,242 ms cumulées) et `a54c7cc3` (frame 9207, 138 images/5,008 s, 27,556 FPS, 32 938 contentions / 972,008 ms cumulées). Aucune attente individuelle >=1 ms ni contention TextureCache dans ces deux fenêtres ; pas de comparaison A/B à scène contrôlée. Le vendor `637edccbbf9dc403008192eaf04b14615b0500e2`, épinglé par le moteur `d470d5d9`, regroupe les régions consécutives d'un même buffer dans `CommitAsyncFlushesHigh` (maximum 8, capacité inline Vulkan), sans réordonner ni retarder la publication. Modèle C++20 O2 UBSan hôte, 10 000 cas : 637 923 commandes individuelles contre 282 335 groupées, ordre des régions, plages async, offsets normalisés et usages identiques. Ce modèle n'exécute ni Vulkan ni le runtime PS5. Gates vendor RangeSet ABI / race CPU-write readback / QA vertes ; CI moteur du couple en cours ; natif non déclenché. Les captures ne prouvent pas que ce chemin explique tout le retard HUD/Pause. Le bouton Plus est publié par l'émulateur, consommation invitée non établie. P0 fermeture et P1 fluidité/fidélité restent ouverts console.

> **FC27 NS1 — récupération WSI, 24/11 :** le présentateur natif sélectionné par `headless/vulkan.cmake` pouvait relancer `CopyToSwapchainImpl` sur `VK_ERROR_SURFACE_LOST_KHR` même après un `vkQueueSubmit` réussi. La frame avait déjà consommé `render_ready` et engagé `present_done`. [Spécification Vulkan WSI](https://docs.vulkan.org/refpages/latest/refpages/source/vkQueuePresentKHR.html) : les attentes de présentation peuvent être mises en file malgré la perte de surface. Le correctif conserve les reprises avant soumission, propage la faute après soumission via le latch GPU existant, sans réutilisation ni achèvement fictif. Modèle local O0/O2 UBSan : 3 000 cas par optimisation, 300 doubles attentes invalides avant, 0 après. Contrat source-extrait ajouté au test de drain natif existant (CI à confirmer). Cas d'erreur prouvé statiquement, **non observé dans la capture FC27** ; aucun gain FPS revendiqué, pas de build natif.

> **FC27 NS1 — replay 24/11, capture du 23/11 15:16 :** source journal `d2bfe34d3c75d5df20319eeeaa5360a06ddc1e83`, gitlink `a6240909b823492d9ff20070c09387a732d83007`, [build d'origine 45182794183](https://github.com/niakw/ProsperoEden-Encore/actions/runs/45182794183), ELF non strippe de l'artefact 14823836660 : SHA-256 `b9e477c5416a18d03d2978d0880ebdece5389203838878fe08fa0d71613936ee`, .text 0x27d6b40 conforme au rapport. Pile symbolisée en offsets ELF (pas d'ajout du load bias) : 0x41f55 terminate, 0x5b4ebf nvhost_as_gpu::~nvhost_as_gpu, 0x306d05 table NVDRV, 0x305a62 Module::~Module, 0x5fafc8 NVDRV::~NVDRV, 0x521331 factory, 0x2d6cee map factories, 0x2d393e ServiceManager::~ServiceManager, 0x29c43f ShutdownMainProcess après ShutdownCores (désassemblage confirme). Adresses stack non vérifiées par l'outil de crash ; pas de hash eboot console, mutex individuel non attribué. Le vendor `44540549` libère les factories après CloseServices/services.reset et avant ShutdownCores, hors mutex SM ; nvhost_as_gpu propriétaire commun confirmé CMake. Replay hôte O0/O2 UBSan du corps SM actuel avec objets kernel simulés : 600/600 anciennes destructions après retraite vs 0/600 nouvelles, par optimisation ; ce n'est pas une exécution réelle du kernel PS5. P0 fermeture reste ouvert console. 82 fenêtres FC27 uniquement, 260 misses uniques (196 graphics, 64 compute), 29 pauses >100 ms, dont trois fenêtres lentes sans miss/wait journalisé. Pic 40504 contentions/1209.669 ms cumulées, aucune attente >=1 ms dans cette fenêtre ; ne pas assimiler à un gel de 1.2 s. Source `2bc05d2e` élimine le double préwarm (128+128, 740+599 ms observés). Pas de simulation NS2, pas de nouveau build natif, pas de gain FPS revendiqué.

> **Fermeture FC27 — candidat runtime 23/11 :** vendor runtime `603e0d5c` (gitlink candidat `593bc9ee`, correction test-only) conserve l'ordre de teardown corrigé et ajoute deux protections causales : `ServerManager::LoopProcess()` joint ses workers additionnels avant destruction de l'état de service porté par l'appelant, et `ServiceManager::RegisterService` respecte le `max_sessions` demandé au lieu d'une capacité fixe. Source qualifiée par blobs exacts ; **validation PS5 encore requise** avant de classer le crash manuel résolu.

> **Essais FC27 PS5 du 23/11 (binaire moteur `25f12c02`, vendor `716e069f`) :** 2 arrêts natifs à la fermeture manuelle, `recursive_mutex lock failed: Invalid argument`, thread main (250 s / 342 s). Journal : `gpu_core.reset`, `kernel.CloseServices`, `services.reset` achevés avant exception. Correctif de durée de vie SM [vendor `09ce0af1`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/09ce0af1ccf20a1f9278ed4ab401729768b1f925) intégré **sans validation console**. FC27 a 43 fenêtres de ~5 s, médiane 30 FPS, minimum 16,747 FPS, pire frame 1 422,896 ms, 9 fenêtres sous 29 FPS et 24 événements >100 ms ; une fenêtre a BufferCache 7 552 contentions / 206,239 ms d'attentes cumulées ; `surface.cpp format=0` et Fermi2D volume-slice non résolus. P0 fermeture et P1 fidélité/frame pacing **ouverts**. Voir [architecture mémoire invitée](EDEN_ENCORE_GUEST_MEMORY_NS1_NS2_PS5_ARCHITECTURE.md).

**Suivi exécutable des optimisations restantes :** [F07_REMAINING_OPTIMIZATION_CHECKLIST.md](F07_REMAINING_OPTIMIZATION_CHECKLIST.md) — une case par contrôle, séparant décisions pré-build et preuves console post-build. Ne pas confondre nombre de cases et nombre de patchs nécessaires.

**Date de référence historique :** 28 octobre 2026. **Branche actuelle : `main`** depuis le 30 octobre 2026. L'ancienne branche `dev/ps5-sparse-jit` n'est plus éditée ; ses cinq derniers correctifs ont été fusionnés via PR #5. Les résultats historiques liés à cette branche ne prouvent pas les CI récentes de `main`.
**Source relue :** `3ca07a442d1fd85aa0cc5de08eb02099c46f2bac` (avant création de ce suivi).
**Priorité produit :** fluidité réelle de FC 27, HUD/maillots/textures corrects, commandes réactives et absence de gel. **F07 ouvert.**

> Ce fichier est le point d'entrée des priorités. Les documents d'audit référencés plus bas contiennent le détail technique. Aucun test hôte ni build PS5 ne permet, seul, de conclure à un correctif visible en jeu. Les mesures console restent privées.

## Référence CI native figée — 28 octobre 2026

**Dernier SHA source 4/4 vert :** `d2c3713a44e30e0be2e55a308d55d55a74b0e660` (branche unique `dev/ps5-sparse-jit`). Vérification des statuts GitHub effectuée après achèvement, et non extrapolée depuis la file d'attente.

| Validation sur ce même SHA | Exécution | Résultat |
| --- | --- | --- |
| Core fast gate (hôte) | [40639033832](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033832) | **SUCCESS** |
| Source preflight (hôte) | [40639033849](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033849) | **SUCCESS** |
| Build/package natif PS5 | [40639033809](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033809) | **SUCCESS** |
| CodeQL, C++/Python/workflows | [40639033748](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033748) | **SUCCESS** |

**Livrables de la même compilation :**
- [Archive FTP PPSA99008](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033809/artifacts/12794798659) — 38 037 087 octets (archive GitHub) ; empreinte GitHub `sha256:b785766e317271ffc9b3d4d9675f56c5a9e71e1125531d0bcb5661b2ec8ad09a`.
- [Bundle release compilé](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40639033809/artifacts/12795117950) — 190 398 563 octets ; empreinte GitHub `sha256:7dd3249a4c43c245fcb40bd96a97a3203f8ecd5da3d5f8dada9864773836e780`.

**F07 depuis la dernière mesure console :** le mode fast-first est actif par défaut dans le paquet natif ; option de comparaison par titre `fast-pipelines.txt` contenant `off`, lue depuis `Eden::ConfigDir()`. Les tests O0/O2 ont confirmé les chemins compilés du profil. P0.4 : échec de conversion **après admission** rattrapé par une publication de décodage invalide, suppression du contexte et conservation de `CpuModified`; les pixels partiels ne sont pas publiés. P0.3 : un décodage encore incomplet est sondé via `complete.load(acquire)` sans prendre le mutex du worker sur chaque frame ; le verrou est conservé pour lire le résultat terminé. Générateur d'overlay natif et tests source-extraits mis à jour ensemble.

**Ce que les quatre succès ne prouvent PAS :** le temps réel de première traduction guest CFG/IR/SPIR-V (**P0.1 toujours ouvert**), les attentes Vulkan au premier pipeline (**P0.2 ouvert**), la réduction de contention du HUD sur console (**P0.3 ouvert côté mesure**), la fraîcheur effective des textures/HUD à l'écran (**P0.4 ouvert côté console**), et les freezes guest IPC/pause/mi-temps. Le résultat `F01–F06 = 6/6` reste une preuve **hôte**, pas console.

**Décision de stabilisation :** conserver le commit `d2c3713` comme base binaire PS5 qualifiée CI. Aucune nouvelle modification opportuniste du moteur, ni test console demandé automatiquement : mesurer en campagne groupée lorsqu'elle sera autorisée, plutôt que casser la seule preuve 4/4 obtenue en multipliant les commits.

## États et règle de preuve

- **INTÉGRÉ (SOURCE)** : le chemin sélectionné est présent dans la branche ; pas de certification de son exécution sur PS5.
- **HÔTE** : test reproductible C++/Python/source sur le périmètre annoncé (souvent O0/O2 ou GPU simulé).
- **CI/BIN** : prévalidation complète, fast gate et vrai paquet PS5 réussis **sur le même SHA**, non « skipped ».
- **CONSOLE** : firmware 13.60, jeu, scène, paramètres et résultats réels comparables ; exigé pour déclarer jouabilité et gain de FPS.
- **OUVERT** : défaut observé non levé ou explication causale non démontrée, même lorsqu'un correctif partiel est intégré.

### Priorités fonctionnelles (ordre de traitement)

| Priorité | Sous-système et sources actives | État établi au 26/10 | Travail vérifiable pour fermer |
| --- | --- | --- | --- |
| **P0.1** | Première utilisation des shaders — `vk_pipeline_cache_cost.cpp::CurrentGraphicsPipelineSlowPath / CreateGraphicsPipeline` | **OUVERT**. Construction Vulkan parallèle et préchauffage borné à 8 entrées présents ; traduction guest IR → SPIR-V encore **synchrone au premier cache miss**. Tests hôte sur préchauffage/persistance, pas de réduction mesurée des à-coups PS5. | Isoler coût CPU de traduction vs création Vulkan sans écrire à chaque draw ; reproduire un problème exact, corriger sans shader invalide ni ordre de draw cassé. |
| **P0.2** | Attente des pipelines — `vk_graphics_pipeline_cost.cpp::ConfigureDraw`, scheduler/worker Vulkan | **OUVERT**. Chemin ready avec acquire et court-circuit ; une compilation non terminée pose toujours une **attente ordonnée** dans le worker. Correctifs de publication et callbacks testés sur hôte. | Mesurer l'attente réelle par fenêtre de frame et séparer compilations froides/attentes ; conserver les dépendances et fences, ne jamais réutiliser un pipeline non prêt. |
| **P0.3** | Contention caches buffer/texture — `vulkan_rasterizer.cpp::PrepareDraw/OnCPUWrite`, `vk_graphics_pipeline_cost.cpp`, `vk_texture_cache_cost.cpp` | **OUVERT**. Preflight, réutilisation sampler et exclusions de chemins chauds déjà intégrés. Les journaux montrent des attentes corrélées en partie aux retards, mais pas la causalité complète. | Identifier propriétaire et durée **sous verrou**, phase upload/désentrelacement, soumissions et attente GPU ; test régression avant toute réduction de verrou. |
| **P0.4** | Fraîcheur HUD, textures et transition blit → pipeline → present | **OUVERT**. Fix `DrawTexture` → `Scheduler::InvalidateState`, reprise TIC/TSC, barrières et tests hôte présents. Les bandeaux noirs / textes retardés restent observés sur console dans la version testée du 25/10. | Prouver que la **révision d'image/pixels** change bien jusqu'à la présentation, distinguer absence de draw, mauvais descripteur et ancienne image présentée ; confirmer sur PS5. |
| **P1.1** | JIT A32/A64, compilation/invalidation, progression guest | **PARTIEL / NON QUALIFIÉ CONSOLE**. Un seul sparse JIT natif est sélectionné, voir le tableau dédié. Les pauses longues et la progression CPU invité pendant les à-coups ne sont pas attribuées. | Mesurer compile/invalidation/états de threads et relier à l'image produite, tester cycle lancement → invalidation totale → recompilation → retour bibliothèque. |
| **P1.2** | HLE/NvDisp/Host1x/BufferQueue → renderer → présentation, manette → NPad | **HÔTE 6/6 F01–F06, CONSOLE OUVERTE**. Chaînes F05/F06 testées avec adaptateurs/WSI simulés ; 30 callbacks/s ne prouvent pas un match qui avance. | Distinguer jeu bloqué, guest éveillé sans progrès, nouveau rendu non présenté, HUD stale et commande retardée. |
| **P2.1** | VRAM, GC, mémoire directe, 4× OOM | **PARTIEL**. Budgets/limites prudents, observabilité de l'OOM, pas d'arbitrage dynamique JIT↔GPU↔guest intégral prouvé. | Gérer le 4× séparément du 1× ; suivre direct-mem libre/plus grand bloc, allocations VMA, scans et relance, sans agrandir aveuglément les caches. |

### Sparse JIT PS5 : ce qui est réellement fait

| Composant | État source/hôte | Ce qui **n'est pas terminé** |
| --- | --- | --- |
| **Unique allocator natif** | **INTÉGRÉ** : `headless/jit-allocator.h` réserve deux vues RX/RW et ne retombe plus sur le JIT dense en PS5 natif ; `main.cpp` impose `ProbeSparseJitAlias()` avant démarrage du titre. Sélecteur release natif contrôlé par `check-native-sparse-jit-release-selector-host.py`. | Validation de l'alias avec firmware 13.60 et capture d'un lancement effectif ; si l'alias échoue, démarrage refusé (aucun fallback dense). |
| **RAM physique à la demande** | **INTÉGRÉ + témoins HÔTE** : `BlockOfCode::EnsureMemoryCommitted` et `src/memory_pages.cpp` engagent par blocs physiques de 2 Mio au lieu de réserver tout le physique à la création ; taille d'arène virtuelle fixe pour préserver les adresses relatives. | Prouver l'engagement progressif, les plafonds et la résilience mémoire dans FC27 et BOTW sur longue session. Une vraie saturation peut encore provoquer `bad_alloc`/arrêt du titre. |
| **Retour de RAM JIT** | **INTÉGRÉ + témoin HÔTE** : `TrimSparseJitCode` peut décommitter la queue uniquement après invalidation **complète et quiescente**, protéger les deux alias puis libérer le backing ; `check-native-sparse-jit-trim-host.py` valide un modèle natif extrait. | Ni récupération fine à chaque invalidation partielle, ni arbitrage continu pression RAM JIT/GPU/guest, ni preuve de cycles réels d'arrêt/reprise PS5. |
| **A32/A64 code lifetime** | **SOURCE / HÔTE partiel** : plans d'arènes et gardes de capacité, alias memo/invalidation générationnelle ; plan physique distinct du virtuel. | Corréler les longs ralentissements aux compilations réelles, confirmer invalidations concurrentes/quiescence sur matériel. |
| **Répartition CPU/compilation shaders** | **POLITIQUE INTÉGRÉE / CONSOLE NON MESURÉE** : le nombre de workers est limité par le masque d'affinité effectivement exposé et les réservations pour workers primaires ; la présence de CPU logiques ≠ cœurs physiques distincts. | Aucune preuve que l'émulateur exploite « 100 % » du CPU ni que davantage de workers améliore les latences. Démontrer temps CPU, contention, GPU idle/busy par phase avant adaptation. |
| **Vulkan, RADV et VRAM partagée** | **ADAPTATIONS INTÉGRÉES / PARTIEL** : compilations de pipelines asynchrones, caches persistés, textures/barrières synchronisées et mesures de pression ; préchauffage de **8** pipelines, pas précompilation totale. | Premier usage synchrone restant, attente pipeline worker, contenu HUD, contrôle effectif pression mémoire GPU et cadence stable. |
| **Robustesse livrable** | **CI/BIN 4/4 VERT au `d2c3713`** : profil release natif unique et ID `PPSA99008`, artefacts GitHub récupérables, fast gate + preflight + build/package + sécurité réussis sur le même SHA. | Campagne console groupée non effectuée : firmware, mémoire native, fluidité, HUD et redémarrage restent à qualifier. |

**Attention :** « sparse JIT intégré » ne signifie **ni** « JIT terminé », **ni** « GPU/CPU utilisés au maximum », **ni** « FC27 jouable sans saccades ». La console réserve des ressources au système et les temps de synchronisation réels comptent davantage que la saturation CPU/GPU. Les anciennes notes « sparse DEV seulement » de documents historiques ne décrivent plus la sélection `PS5_NATIVE` actuelle.

## P0.4 — sélection d'une image réellement fraîche à la présentation

Correctif du 27/10 : le framebuffer accéléré ne doit pas sélectionner un
`ImageView` dont le backing est `Remapped` ou dont les pixels invités ont
été modifiés (`CpuModified`) sans rafraîchissement de l'image Vulkan.
Dans `TryFindFramebufferImageView`, ces candidats sont désormais exclus
**uniquement sur PS5**. Sans vue accélérée admissible,
`RasterizerVulkan::AccelerateDisplay` laisse `Layer::ConfigureDraw`
utiliser `UpdateRawImage`, qui lit et charge le framebuffer invité actuel.
Les vues GPU propres continuent d'utiliser le chemin zéro-copie habituel.
En complément, `RasterizerVulkan::AccelerateDisplay` exécute maintenant
`gpu_memory->FlushCaching()` **avant** la prise du mutex texture ;
ainsi un remappage invité en attente ne peut pas faire sélectionner
un ancien framebuffer accéléré après le changement de mapping.
La source active, le générateur d'archives pinnées et le témoin C++ -O0/-O2
sont modifiés ensemble. Cela ferme un chemin de réutilisation périmée,
**pas** la validation finale des pixels/HUD sur l'écran de la console.

## Référence console et critères d'acceptation

- Baseline réellement observée et **non remplacée par des hypothèses** : `cd4857c8` (25/10), à 1440p/1× : 204 fenêtres de 5 s, FPS médian 29,56, minimum 14,48, frame la plus lente 689,834 ms et 142 retards >100 ms ; à 2160p/1,25×, pire frame 977,578 ms. Ces sessions **ne sont pas** des A/B contrôlés. Les latences des menus et le HUD tardif subsistent.
- Baseline ressentie la plus jouable : **cache vidé + journalisation détaillée désactivée**, sans constituer une preuve que les logs ou caches sont la cause.
- **Avant test PS5** : échec-before/réussite-after hôte (si bug nouveau), source propriétaire effective et ses gardes, fast/preflight verts et ZIP PS5 de **même commit**. Pas de multiplication des microtests console.
- **Test final groupé** : même scène FC27 1440p/1×, mêmes options, cache défini, logging OFF, comparer retards >50/>100 ms et pire intervalle, nouveaux pixels HUD, maillots/terrain, latence pause/manette, stabilité/retour à l'accueil et réouverture. Tests BOTW de compatibilité et de redémarrage ensuite. Des FPS affichés ≠ fraîcheur d'image ni simulation invitée.
- **Clôture F07** uniquement après disparition vérifiée des saccades bloquantes et HUD retardé/absent sur PS5 réelle. **F01–F06 : 6/6 hôte ; pas 6/6 jeu.**

## CI — point de capture

À l'instant du contrôle du SHA `3ca07a442`, les workflows suivants **n'avaient pas encore de résultat de succès final** :
- [Prévalidation #40398310462](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40398310462) : en attente.
- [Compilation native #40398310477](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40398310477) : en cours.
- [Sécurité #40398310506](https://github.com/niakw/Prospero.Eden-Encore/actions/runs/40398310506) : en cours.
- Les anciens échecs au `bbc097f` portaient notamment sur deux défauts indépendants : commentaires `//` dans `headless/CMakeLists.txt`, et harnais dense qui ne compilait plus contre l'unique sparse JIT. Correctifs commits `f386d8c`, `93bb6d0`, `3ca07a4`. **Les correctifs ne constituent pas un CI vert.**
- Tout commit ultérieur (y compris ce document) exige de consulter **ses propres** résultats CI, pas ceux d'un commit précédent.

## Règle anti-boucle et prochain ordre concret

1. **Stabiliser le build :** fast gate, prévalidation, build natif, sécurité sur le même commit, réparer seulement les échecs prouvés. Une doc ou un harnais de test réparé n'est pas un gain FPS.
2. **P0.1 + P0.2** : première traduction de shader et éventuel `wait` du pipeline dans le worker Vulkan ; révéler précisément où le frame est retenu. Ne pas désactiver les fences ou forcer la publication d'un pipeline inexécutable.
3. **P0.3 + P0.4** : retrouver l'origine exacte de la contention et du HUD obsolète ; préserver cohérence TIC/TSC, DMA, barrières et ordre de présentation.
4. **P1.1 + P1.2** : après stabilité P0, qualifier mémoire sparse JIT sur vraie PS5, progression A32/A64 et relation commandes → guest → image.
5. **P2** : pression VRAM/direct-mem et OOM extrême, puis réglages visuels seulement quand le chemin principal est stable.
6. **Une campagne console**, une fois le paquet complètement vert et le lot P0 testable. Aucun nouveau « 7/7 » tant que la jouabilité n'est pas prouvée.

## Réutilisation ciblée depuis la branche expérimentale — 26 octobre

Le lot **R01** a été adapté dans les sources natives de production : compteurs
séparés des composites Vulkan, images réelles/générées mises en file, images
ignorées, écrans de chargement et retours d'appel `Present`. La mesure n'est
active qu'en profil de diagnostic détaillé ; les tests C++ natifs, analyseur
hors-ligne, replay F03/F05 et contrôle de parité du générateur sont intégrés.
**État : SOURCE INTÉGRÉE, CI ET CONSOLE NON QUALIFIÉES** ; aucun gain FPS/HUD ne
peut encore être revendiqué. R03 RADV/SPIR-V, R04 AudioIn/RomFS et R06
frame generation restent hors de ce lot (pas de fusion globale). Détails :
[FC27_R01_SOURCE_TELEMETRY_PORT_2026-10-26.md](FC27_R01_SOURCE_TELEMETRY_PORT_2026-10-26.md).

## P0.1 — temps de traduction des shaders, détail RELEASE

Une première création de pipeline appelle déjà des phases CPU distinctes
qui restaient masquées par les anciens timers Vulkan DEV. Le chemin natif
sélectionné mesure maintenant en **diagnostic détaillé uniquement** :
`shader_pool_reset`, `shader_cfg`, `shader_ir`, `shader_spirv`,
`shader_module`. Les durées, sous-phases de `graphics_pipeline_create`,
ne doivent pas être additionnées comme une seule frame si plusieurs workers
les rapportent. Aucun shader, fence ni ordre de dessin ne change.
**F07 reste ouvert :** c'est une attribution, pas un gain FPS démontré.
Le chemin silencieux ne prend aucun chronométrage supplémentaire.

## P0.2 — coût des attentes de pipeline Vulkan

Le chemin graphique et compute conservent leur vérification de disponibilité
acquire avant d'enregistrer et d'exécuter la callback du scheduler. Si la
compilation est encore en cours **au moment réel de la callback**, la section
bloquante signale maintenant respectivement `graphics_pipeline_wait`
ou `compute_pipeline_wait` dans `EDEN_GPU_CACHE_PHASE`, uniquement lorsque
la journalisation détaillée est activée. Cela mesure mutex + condition
d'attente, et non du temps GPU. Les tests extraient la callback C++ et couvrent
pipeline prêt en avance, construction inachevée, profil silencieux, et échec
de pipeline compute. Aucun `wait`, fence ou ordre de commande n'est supprimé.
**Ce changement apporte une attribution des blocages, sans gain FPS revendiqué.**
Les coûts agrégés des différents threads ne valent pas durée d'une frame.

## P0.2 — préservation des workers shader après annulation

Le générateur Vulkan et la source active dissocient l'annulation du lecteur
de cache de celle du pool de compilation PS5.
`StatefulThreadWorker::WaitForRequests(stop_token)` appelle
`request_stop()` sur **tous** les workers lorsque le jeton de chargement
est annulé. Un retour au lanceur pendant un chargement pouvait ainsi
rendre les compilateurs indisponibles pour les nouveaux shaders.

Sur PS5, `workers.WaitForRequests()` attend seulement la fin des
huit jobs de préchauffage au maximum, sans stopper les workers.
Les autres plateformes conservent `WaitForRequests(stop_loading)`.
Le test hôte reproduit une annulation après admission des jobs puis
l'acceptation d'un nouveau shader. Il n'y a aucune nouvelle attente
dans la boucle de dessin. Le gain FPS et le HUD restent à qualifier
sur matériel.

## Dossiers de preuves existants

- [F07 — priorités et mesures](FC27_F07_STUTTER_HUD_PRIORITY_2026-10-26.md)
- [F07 — audit transversal et sparse JIT](FC27_F07_CROSS_SYSTEM_OPTIMIZATION_AUDIT_2026-10-26.md)
- [F01–F06 — critères de sortie, traces et historique CI](FC27_EXIT_GATES_2026-10-22.md)
- [Une seule version PS5 livrable](EDEN_ONE_SHIPPING_PROFILE_2026-10-26.md)
- [Tableau à deux axes — historique des fichiers examinés](EDEN_TWO_AXIS_PROGRESS_2026-10-20.md)
- [Architecture native et contraintes PS5](PS5_NATIVE_ARCHITECTURE.md)

**Ne pas réutiliser les compteurs documentaires « fichiers restants » comme nombre de corrections requises :** inventaire, optimisation et qualification sont trois axes différents.

## P0.2 — vie des compilations optimisées en attente (27 octobre)

Le chemin « fast-first » maintenait `OptimizeState::running=false` entre
`QueueWork` et le début effectif du worker : le destructeur pouvait alors
libérer un `GraphicsPipeline` encore capturé par un job en file. La correction
marque le travail **en attente avant publication**, puis libère cet état pour
toutes les sorties (annulation avant démarrage, exceptions, fin normale et
échec de l'admission dans la file). Elle ne publie plus un pipeline optimisé
si le pilote retourne un handle Vulkan nul. Le témoin C++ natif vérifie les
cycles annulation/fermeture, pipeline manquant et refus de file, tandis que la
reproduction du générateur Vulkan conserve la parité avec la source sélectionnée.

C'est un correctif de **durée de vie et de validité des pipelines**, sans preuve
de réduction des saccades, ni levée du F07 sur console.

## Dernière base CI pleinement vérifiée

Sur `d76fc53a9ae553eef61e0898195d5ea374b1b2b0`, les quatre jobs
(native build, fast gate, preflight complet, analyse de sécurité) sont
`SUCCESS`. Toute modification après ce commit doit faire ses propres
contrôles CI au même SHA ; un résultat antérieur n'est pas transférable.

## P0.1 — rattrapage borné des shaders compute (27/10)

Une traduction compute retournant un pointeur nul demeurait en cache sans
nouvelle tentative. Le chemin natif PS5 permet maintenant **une seule reprise
après deux secondes**, bornée à **32 clés échouées**, sans lecture d'horloge ni
compilation supplémentaire pour les compute pipelines déjà valides. Un échec
persistant ne provoque aucune boucle. La source native et sa reproduction
Vulkan sont synchronisées ; un test C++ extrait la vraie politique et couvre
O0/O2 et le budget de retries. Le défaut distinct d'un handle Vulkan qui
échoue après création asynchrone n'est pas traité ici. **F07 et la preuve
HUD/FPS console restent ouverts.**

## P0.2 — fermeture du compteur de compilation compute

En production native, la notification shader-building du constructeur
compute précède les opérations d'initialisation du layout et l'admission
au worker. Une exception sur ces chemins pouvait garder le compteur en état
« compilation en cours ». La garde RAII native retourne maintenant la
notification avant le transfert ; après transfert, le SCOPE_EXIT existant de
la callback reste son unique propriétaire. Le test hôte reproduit la fuite
sur l'ancienne route et vérifie préparation échouée, file fermée, compilation
inline et worker différé en -O0/-O2. Aucun changement de synchronisation
des ressources invitées ni d'attente GPU. F07 console non qualifié.

## P0.4 — restauration de texture après erreur d'upload

TextureCache::RefreshContents efface CpuModified avant staging, copie et barrière Vulkan. Une exception sur ces étapes laissait une image considérée propre sans upload terminé. La source PS5 restaure maintenant CpuModified et annule le suivi de pages si cet upload synchrone échoue. Un upload et sa barrière terminés conservent l'état propre. Le générateur, l'en-tête actif et le témoin hôte O0/O2 sont synchronisés. Pas de modification aux branches de retour MSAA/async. Pas de preuve de correction du HUD/FC27 sur console.

## P0.3 — attribution compute du verrou buffer/texture

`DispatchCompute` acquiert la paire de mutex buffer/texture puis exécute `Configure` et la préparation des commandes. Jusqu'ici ses coûts ne contribuaient pas aux phases `pair_wait/pair_held` réservées aux draws graphiques. Trois phases spécifiques `compute_pair_wait`, `compute_pair_held`, `compute_configure` distinguent désormais sur le chemin PS5 l'attente de la paire, la durée sous verrou et la configuration du shader compute, avec le même échantillonnage 1/16 exclusivement en Detailed Logging. Aucun nouveau verrou, barrière, drainage ni appel d'horloge en mode silencieux. Le test hôte verrouille la parité entre enum/rapport, vrai chemin source et générateur; ce lot est un instrument de diagnostic, pas encore une optimisation FPS.

## F07 — réutilisation du quota des reprises de shaders échoués (27 octobre)

Les budgets natifs de métadonnées de reprise (64 clés graphiques et 32 compute)
comptaient encore les tentatives **déjà consommées mais toujours en échec**.
Après saturation, un nouveau shader transitoirement indisponible pouvait
rester définitivement nul, sans accès à son unique reprise différée. Le suivi
est désormais libéré après chaque tentative, réussie ou non : l'entrée nulle
du cache de pipeline continue à interdire toute nouvelle tentative pour cette
même clé. Aucun travail supplémentaire sur les shaders valides ni dans la
boucle chaude. Témoins source-extraits O0/O2 : épuisement initial du quota,
réutilisation, absence de seconde reprise et conservation du délai de 2 s.
**Correctif source/hôte à qualifier en CI ; pas de gain FPS/HUD démontré.**

## F07 P0.4 — rollback texture avant enregistrement (27 octobre)

Sur PS5, `CpuModified` était effacé avant `TrackImage`, alors que le
rollback n'était installé qu'après les chemins asynchrones et MSAA.
Une exception lors du suivi pouvait donc laisser une texture non rafraîchie
considérée propre. La garde couvre désormais l'enregistrement ; les retours
MSAA et asynchrones réussis marquent la prise en charge comme terminée.
Le test F04 source-extrait reproduit une exception après suivi partiel,
vérifie l'annulation du suivi et la publication à la prochaine tentative.
**Validation hôte/CI et résultat console encore nécessaires.**

## F07 P0.4 — admission des décodages asynchrones (27 octobre)

Dans le chemin natif, `QueueAsyncDecode` positionnait `IsDecoding` et
inscrivait le contexte avant la préparation des pixels puis `QueueWork`.
Une exception pendant la préparation ou un refus d'admission pouvait laisser
un contexte incomplet sans worker et une image bloquée en décodage. Le
rollback restaure l'ancien état `IsDecoding` et supprime uniquement le
contexte **non admis** ; le décodage précédent reste intact s'il existe.
`QueueAsyncUnswizzle` n'active désormais `IsDecoding` qu'après
l'insertion effective de sa tâche. Témoins C++ `-O0`/`-O2` avec
refus d'enqueue, préparation interrompue et décodage antérieur.
**CI complète et comportement console encore à confirmer ; pas de preuve
de gain FPS.**

## F07 P0.4 — durée de vie des contextes de décodage asynchrone (27 octobre)

Le chemin de consommation des décodages terminés détenait un
`std::unique_lock` sur le mutex du contexte pendant
`async_decodes.erase(i)`. Cet effacement détruit le contexte et son
mutex **avant** que le verrou soit détruit : durée de vie invalide.
Le port natif déverrouille explicitement avant les deux effacements.
Il vérifie également que la longueur décodée correspond à la taille
**actuelle** de l'image avant copie vers le staging. En cas de révision
obsolète, aucun octet n'est copié : l'image est requalifiée
`CpuModified`, désenregistrée si suivie, puis éligible à un nouvel
upload. Le témoin C++ reproduit exactement le `TickAsyncDecode`
actif en `-O0` et `-O2`, avec mutex instrumenté et contrôle de taille.
**Source et témoin intégrés, CI/native/console à qualifier.**

## F07 P0.4 — écriture CPU pendant un décodage en cours (27 octobre)

`RefreshContents` effaçait `CpuModified` puis pouvait placer un deuxième
`QueueAsyncDecode` alors qu'un décodage plus ancien détenait `IsDecoding`.
Une nouvelle révision HUD était ainsi susceptible d'être effacée ou
supplantée par une image obsolète. Le chemin PS5 quitte maintenant
`RefreshContents` **avant** d'effacer `CpuModified` si `IsDecoding`
est déjà actif. Après achèvement de l'ancienne opération, la révision
reste candidate au rafraîchissement normal. Le témoin F04 source-extrait
couvre les écritures concurrentes, l'absence de deuxième admission et
la reprise après achèvement. Tests CI / console encore à confirmer.

### F07 P0.4 — rejet d'une révision décodée obsolète à taille inchangée

Si le CPU modifie l'image pendant l'opération, le décodage antérieur est
également rejeté dans `TickAsyncDecode` même si le nombre d'octets est
identique. Cela empêche les anciennes données du HUD d'être publiées
après une nouvelle écriture ; la révision CPU reste sale et sera reprise.
Témoin source-extrait étendu avec texture de même taille, décodage
terminé, écriture CPU concurrente et contrôle de l'absence d'upload.
Qualification CI/native/console toujours requise.

## F07 P0.2 — laisser les pipelines compute de premier usage prioritaires

Le worker facultatif d'optimisation graphique attendait les builds graphiques
froids, mais ignorait les compilations compute en attente. Un nouveau
`DispatchCompute` pouvait donc subir la concurrence du compilateur
spéculatif. Le port natif compte maintenant les builds compute acceptés
dès l'admission en file, puis libère ce compteur sur achèvement et refus.
`VkPipelineOptimize` patiente tant que graphics **ou** compute reste en cours,
sans attente additionnelle sur le thread GPU. La sortie anticipée lors de
l'arrêt du jeu reste active. Qualification CI et résultat console à confirmer.

## F07 P0.1/P0.2 — priorité compute pendant CFG/IR/SPIR-V

La priorité introduite pour les builds compute ne commençait qu'au moment
de `QueueWork` dans le constructeur du pipeline, tandis que CFG, IR et
SPIR-V avaient **déjà été traduits synchroniquement** sur le thread GPU.
L'optimiseur graphique facultatif pouvait donc continuer à utiliser les
ressources CPU/Vulkan pendant ce travail nécessaire au dispatch courant.
Sur PS5, un scope RAII compte maintenant cette phase **avant** la traduction
compute, uniquement si `build_in_parallel` est activé. Le constructeur
garde sa propre réservation jusqu'à la fin du build driver. L'exception,
le retour anticipé et l'échec d'une traduction décrémentent le compteur
via le destructeur, sans nouveau verrou ni attente sur le thread graphique.
Le préchauffage synchrone du cache disque ne participe pas à ce compteur.
**Contrats hôte et build natif requis avant toute validation de performance.**

## F07 P0.4 — annulation des uploads GPU unswizzle devenus obsolètes (27 octobre)

Une opération `TickAsyncUnswizzle` peut s'étendre sur plusieurs images,
avec un buffer différé et des tranches déjà soumises au GPU. Une écriture CPU
ou un remappage intervenant entre deux tranches rend ce contenu ancien.
Le chemin PS5 annule désormais la tâche **avant** la tranche suivante si
`CpuModified` ou `Remapped` est présent. Si le staging a été créé, il
est rendu via `FreeDeferredStagingBuffer` et **jamais** libéré immédiatement.
Le suivi ancien est invalidé, `IsDecoding` est retiré et `CpuModified`
reste actif pour une nouvelle prise en charge sans cooldown artificiel.
La branche normale et le comportement hors PS5 restent inchangés.
Tests hôte et validation native/console encore nécessaires.

L'annulation remet également `current_unswizzle_frame` à zéro : la
prochaine tâche n'hérite pas de la temporisation de quatre images d'un lot
abandonné. Les tâches propres conservent leur temporisation normale.

## F07 P0.4 — validité des tranches BCn 3D GPU (27 octobre)

Le chemin `TickAsyncUnswizzle` calculait `stride` en u32 puis divisait
plusieurs fois par `bytes_per_slice` sans vérifier une valeur nulle ou
une taille de staging divisible en tranches complètes. Un dépassement du
stride u32 ou un dernier lot incomplet risquait une division par zéro ou
une copie de tranche au-delà de l'allocation GPU. Sur PS5, le stride est
élargi avant multiplication, le produit est borné et les dimensions
incohérentes annulent le lot avant tout transfert, en libérant le staging
de manière différée et en conservant `CpuModified`. Le chemin desktop
n'est pas modifié. Qualification CI/native et résultat console à confirmer.

### F07 P0.4 — tranches excédentaires et profondeur nulle

La validation des uploads GPU BCn 3D exige désormais **exactement** autant
de tranches complètes que la profondeur de la texture (voie accélérée mono-
niveau et mono-couche). Une profondeur nulle ou des tranches excédentaires
sont rejetées avec libération différée du staging. Sans cela,
`image.info.size.depth - z_start` pouvait sous-déborder pendant les lots
suivants malgré le premier contrôle de taille. Tests hôte élargis ;
CI et console encore à qualifier.

Le staging PS5 de ce chemin est désormais demandé **après** la validation
des tranches : les dimensions invalides sont rejetées avant toute
allocation GPU différée, évitant des réservations lourdes inutiles. Le
chemin desktop garde l'ordre historique de ses allocations.

## F07 P0.1/P0.2 — priorité de la traduction des shaders graphiques

Comme pour le compute, la traduction CFG/IR/SPIR-V des shaders graphiques
première utilisation est dorénavant comptée dans les réservations de travail
au premier plan **avant** l'admission du pipeline Vulkan sur son worker. Le
worker d'optimisation graphique facultatif attend donc la fin de cette étape,
puis celle du build Vulkan réel. L'ajout PS5 est activé uniquement quand
`fast_first_pipelines` et `build_in_parallel` le sont ; le préchauffage
synchrone des caches disque n'est pas compté. La garde RAII libère la
réservation après succès, retour anticipé ou exception, sans bloquer le GPU.
Pas de preuve de réduction des stutters FC27 sans mesures console.

## F07 P0.2 — période de repos du worker d'optimisation (27 octobre)

Le worker facultatif `VkPipelineOptimize` attendait la fin des travaux
graphiques/compute froids mais pouvait reprendre entre deux vagues de
compilations à quelques millisecondes d'intervalle. Il attend maintenant
**16 ms continus sans traduction ni build de premier usage** avant de
lancer `MakePipeline`. Chaque travail froid nouvellement observé réinitialise
le délai. La vérification de `cancelled` reste effectuée toutes les 2 ms :
la fermeture du jeu n'attend pas la fin de ce repos. Il n'y a ni nouveau
verrou ni délai sur le thread GPU, et les pipelines de premier usage ne
sont pas ralentis par ce garde-fou. Témoin hôte R444 étendu aux vagues
de travail compute qui démarrent après une première période vide.
**CI et effets console à confirmer ; aucune promesse de FPS.**

## F07 P0.1 — correction du lien natif du compteur de compilation (27 octobre)

Le build PS5 du commit `5245190` a échoué à l'édition de liens :
`undefined symbol: Vulkan::pending_first_use_graphics_builds`. La variable
était dans un namespace anonyme, tandis que le cache de shaders cherchait
le symbole externe `Vulkan::`. Sa définition unique est déplacée au bon
niveau ; les réservations, shaders et fences ne changent pas. La source,
le générateur et le témoin hôte sont corrigés de concert.
**À confirmer :** build natif du nouveau SHA puis résultats console.

## F07 P0.4 — rejet des décodages obsolètes après remappage (27 octobre)

Le rejet des décodages asynchrones périmés couvrait `CpuModified` et les
changements de taille, mais pas `Remapped` à taille identique. Sur PS5, le
remappage invalide maintenant aussi l'ancien résultat **avant le staging**,
restaure `CpuModified`, retire le suivi obsolète et évite de republier les
pixels de l'ancienne adresse. Le comportement hors PS5 n'est pas modifié.
Le test C++ source-extrait couvre désormais un remappage de même taille.
**CI/native et effet FC27 sur console restent à confirmer.**

## F07 P0.1/P0.2 — priorité shader dès l'environnement invité (27 octobre)

La réservation de premier usage débutait dans les surcharges de traduction
`CreateGraphicsPipeline(pools, …)` / `CreateComputePipeline(pools, …)` :
l'acquisition synchrone de l'environnement et le recyclage des pools étaient
encore exposés au worker Vulkan d'optimisation facultative. Les deux entrées
runtime réservent désormais la priorité **avant** ces opérations. Les scopes
RAII imbriqués maintiennent la réservation jusqu'au build Vulkan, sans délai
sur le thread propriétaire et sans changer le préchauffage disque.
**Le coût synchrone reste présent ; gain FPS console non prouvé.**

## F07 P0.2 — file des reconstructions Vulkan facultatives bornée (27 octobre)

`VkPipelineOptimize` utilise un seul worker, mais chaque nouveau pipeline
pouvait ajouter une reconstruction spéculative sans limite de file. Les
changements de HUD avec de nombreuses premières utilisations pouvaient donc
laisser un long arriéré, même si le chemin indispensable `MakePipeline`
rapide était déjà disponible. Sur PS5, l'admission facultative est désormais
bornée à **16 travaux en attente ou actifs**, avec compteur atomique sans
mutex GPU. Les travaux excédentaires conservent le pipeline de premier usage
valide sans allocation ni attente facultative. Les places sont restituées
après achèvement, annulation, échec de compilation ou refus de `QueueWork` ;
les exceptions avant transfert de propriété sont couvertes par RAII. Le
chemin desktop et les builds de préchauffage disque ne changent pas.
**Validation CI/native, mesures de latence et absence de régression console
restent nécessaires.**

## F07 P0.3 — écriture DMA inline sans mutex buffer inutile (27 octobre)

`RasterizerVulkan::AccelerateInlineToMemory` bloquait systématiquement
sur `buffer_cache.mutex`, même si **aucun buffer GPU n'avait jamais été
registré sur les pages CPU ciblées**. Sur la source native PS5 et son pont
DEV, le témoin monotone `BufferPages::NeverRegistered` permet maintenant
d'éviter dans ce cas l'appel inutile `InlineMemory`/`WriteMemory` et la
prise du mutex. La copie vers la mémoire invitée précède toujours le test ;
les invalidations textures, pipeline et requêtes suivent comme auparavant.
Les régions inconnues, les tailles supérieures à 256 Kio, les anciennes
occupations et les chevauchements restent dans le chemin verrouillé.
Le premier enregistrement d'un buffer démarre CPU-dirty : une écriture
DMA antérieure à son existence n'a pas d'ancienne version GPU à invalider.
Un harnais extrait le vrai C++ et vérifie cas connus, jamais possédés,
textures seules, chevauchements, grandes plages et adresses sans mapping.
**Effet FPS/HUD et tests console non prouvés.**

## F07 P0.3 — même TIC répété dans plusieurs stages, sous verrou cache

Le précédent raccourci `FillImageViews` ne réutilisait que le TIC
immédiatement précédent. Dans un draw, la séquence A–B–A refaisait donc la
résolution complète de A tout en tenant les mutex textures/buffers. Le
correctif natif PS5 utilise 16 entrées directes **locales à chaque passe**,
sans allocation et sans cache persistant. Les collisions remplacent une
entrée, les identifiants NULL sont relus, et la réutilisation est désactivée
durant suppression/retry ou blacklist/rescale. La méthode épinglée hors PS5
reste inchangée. Le générateur étend désormais le raccourci consécutif fourni par les
**backports Eden actifs** ; la reconstruction ne repart pas de l'archive vierge.

La prévalidation du SHA précédent a échoué sur un **ancien test inline DMA**
qui n'incluait pas `buffer_pages.h` et supposait toujours une entrée dans le
cache buffer. Le témoin est ajusté pour les pages vraiment jamais enregistrées
et pour les buffers enregistrés, sans toucher au contrat runtime.
**Preuves C++ / CI et amélioration FC 27 console restent à valider.**

**Précision CI :** la première ancre de génération ciblait par erreur
l'archive Eden vierge. La source d'entrée réelle est le backport actif.
L'ancre stricte est recalée sur ce dernier, sans modifier le comportement
natif compilé.

### F07 P0.3 — revalidation des hits TIC et de la fraîcheur HUD

Le mémo conserve uniquement la résolution du descripteur. Un hit effectue
encore `PrepareImageView` afin de rafraîchir les pixels modifiés, traiter
les alias et mettre à jour le LRU. De plus, un view `Remapped` déclenche
`VisitImageView` au lieu de réutiliser son ID : un TIC B rencontré entre
A et A peut avoir invalidé l'adresse GPU de la première vue. Le témoin
C++ vérifie les deux scénarios A–B–A (alias devenu dirty et remappage).

## F07 P0.3 — compute sans images : optimisation retirée après audit

La tentative d'éviter `FillImageViews` pour une liste vide a été **retirée** :
même sans vue, cette fonction remet `has_deleted_images` à zéro avant de
poursuivre. Sauter cet appel laissait un indicateur de suppression/retry
potentiellement ancien après des changements de textures. Le coût d'un
passage vide est négligeable devant le risque de manquer une mise à jour.
L'appel inconditionnel d'origine a été restauré en natif PS5 et dans le
générateur. Le test de la vraie fonction C++ démontre que les listes vides,
y compris en mode blacklist, effacent le latch au lieu de le conserver.

## F07 P0.3 — parcours des render targets propres limité aux images présentes

Sur les draws où `Dirty::RenderTargets` est déjà faux, les IDs des huit
attachements couleur et de la profondeur sont stables, et `rt_active_mask`
représente leur présence. Le chemin PS5 parcourt uniquement les bits actifs
avec `std::countr_zero`, préserve l'ordre des slots puis la profondeur, et
appelle `PrepareImageView` pour chaque image réelle avec les mêmes paramètres.
Les vues nulles n'appellent plus la préparation. La branche dirty,
`RescaleRenderTargets`, le rendu desktop et la gestion des clears restent
inchangés. Le témoin C++ extrait la condition et teste le cas vide, les
attachments clairsemés, la profondeur, les clears, la répétition des draws
et le passage par la branche dirty aux optimisations `-O0` et `-O2`.
**Cette réduction de travail sous mutex ne démontre pas encore un gain FPS
réel sur PS5.**

## F07 P0.3 — copie buffer Vulkan vide sans barrière (27 octobre)

`BufferCacheRuntime::CopyBuffer` continuait à construire le vecteur de
`VkBufferCopy` et à appeler le scheduler lorsqu'il recevait **0 copie** et
`barrier == false`. Le chemin natif PS5 retourne désormais avant ces
opérations : aucun transfert, aucune barrière et aucune soumission ne sont
requis dans ce cas. Les handles nuls conservent leur garde initiale, les
copies réelles et les demandes de barrière conservent exactement leur voie
et le desktop n'est pas modifié. Le harnais source-extrait l'amorce C++
réelle et teste handles invalides, copies nulles, barrière seule, 1 et
plusieurs copies, en modes natif/desktop et `-O0`/`-O2`.
**Ce raccourci évite des soumissions inutiles mais n'est pas une mesure
réelle des FPS console.**

## F07 P0.3 — rejet anticipé d'une plage vertex invalide

`BufferCacheRuntime::BindVertexBuffers` calculait une plage vide, inversée
ou hors limites **après** avoir résolu tous les handles et éventuellement
réservé les buffers NULL de remplacement. En PS5 natif la validation de
`GetMaxVertexInputBindings()` passe avant le tableau local et les appels
`Handle()` ; les plages admises conservent leur chemin Vulkan exact. Le
contrôle existant de non-débordement demeure ; un témoin C++ supplémentaire
exécute la nouvelle amorce de méthode avec de vraies résolutions simulées,
prouvant l'absence de lectures/réservations pour les rejets et leur présence
sur une plage valide, à `-O0`/`-O2`. Les sources Eden/backports restent
inchangées ; l'override est reproduit par le générateur Vulkan strict.
**Aucun effet mesuré sur FC 27 console à ce stade.**

## F07 — empreinte historique des copies Vulkan et patches successifs

Le fast gate de `5dc2e7fc` a échoué sur une empreinte SHA-1 du module
`vk_buffer_cache_cost.cpp` **avant** l'optimisation des captures de copies.
La reconstruction du fichier historique annulait déjà les changements
de captures différées et le snapshot de tick, mais pas les deux nouvelles
transformations F07 indépendantes (copies vides sans barrière et validation
précoce de la plage vertex). Le témoin annule désormais ces deux
transformations dans l'ordre inverse directement depuis les ancrages stricts
du générateur, puis conserve la comparaison avec **l'empreinte historique
inchangée**. Un déplacement ou une divergence des blocs natifs fait échouer
le témoin, plutôt que d'actualiser artificiellement le SHA.

## F07 P0.3 — éviter les handles vertex exclus par le plafond Vulkan (27 octobre)

Après validation précoce des plages, `BindVertexBuffers` continuait à
résoudre les handles de toutes les entrées invitées, même lorsque la limite
`GetMaxVertexInputBindings()` tronquait une plage par ailleurs valide.
La branche PS5 prépare désormais seulement les `binding_count` handles
transmis à Vulkan ; les tableaux hôtes trop courts sont rejetés avant
tout accès ou enregistrement différé. Le chemin desktop et l'ordre des
bindings admis restent inchangés. La reproduction strictement épinglée
et les témoins O0/O2 sont mis à jour, y compris la reconstruction de
l'empreinte historique des copies différées. Ce changement ne prouve
aucun gain de FPS ou de fraîcheur HUD sur console.

## F07 P0.4 — exclusion d'un framebuffer en décodage asynchrone (28 octobre)

Le filtre de présentation accélérée écartait déjà les images remappées ou
marquées `CpuModified`. Or cette marque est effacée dès la mise en file d'un
décodage asynchrone : l'image Vulkan précédente pouvait alors être sélectionnée
pendant que le nouveau contenu restait `IsDecoding`. Le chemin PS5 exclut
aussi les candidats en cours de décodage et emploie le téléchargement normal
du framebuffer invité jusqu'à la disponibilité de l'image. Les images GPU
propres restent accélérées ; aucune attente ni lecture d'horloge ajoutée.
La source sélectionnée, la régénération stricte et le témoin C++ O0/O2
couvrent ce passage. **À vérifier par CI sur le même SHA, puis en jeu :**
ce correctif ne constitue pas une preuve de disparition du HUD retardé.


## F07 P0.4 — aliases concurrents de framebuffer (28 octobre)

Audit complémentaire du chemin de présentation accélérée : si plusieurs
images correspondent à la même adresse invitée, écarter seulement l'image
avec `IsDecoding` laisse une autre vue « propre » potentiellement ancienne.
Le chemin PS5 interdit désormais **toute** sélection accélérée pour cette
adresse tant qu'au moins une image correspondante décode de nouveaux pixels ;
il prend la voie existante de chargement des octets invités. Les vues
`Remapped` et `CpuModified` continuent à être filtrées individuellement.
Le témoin source-extrait couvre le cas où la vue propre apparaît avant ou
après celle en décodage, ainsi que la reprise de l'accélération après
publication. Cela garantit un choix conservateur, **pas** la fraîcheur
observée du HUD ni un gain de performances sur console.


## F07 P0.3/P0.4 — sélection framebuffer sans allocation sous mutex (28 octobre)

Sur PS5, la sélection des vues de présentation conservait toutes les images
admissibles dans un `small_vector<4>`, puis lançait un second parcours pour
retrouver la dernière modification. Avec plus de quatre alias simultanés,
le vecteur pouvait allouer sous `texture_cache.mutex`. La branche native
conserve maintenant uniquement l'identifiant et le tick du candidat le plus
récent pendant le premier parcours : **pas d'allocation de liste ni de second
balayage**, à condition qu'une vue soit admissible. Les ticks identiques
conservent le premier candidat, comme `std::ranges::max_element`. Tout
`IsDecoding` correspondant continue d'imposer le repli vers les pixels
invités, même après la rencontre d'une vue propre. Le desktop conserve
strictement son ancienne sélection. Le témoin source-extrait C++ couvre
l'ordre inversé, les égalités, les vues sales/absentes et sept alias en
`-O0`/`-O2`. Optimisation structurelle, **gain de latence/FPS PS5 non mesuré**.


## F07 P0.4 — alias CPU modifié/remappé et ancien framebuffer propre (28 octobre)

Le filtrage précédent rejetait tout `IsDecoding` présent à la même adresse
invitée, mais utilisait encore `continue` pour une autre image marquée
`CpuModified` ou `Remapped`. Lorsqu'un framebuffer possédait plusieurs
images associées à la **même** adresse, une vue plus ancienne mais propre
pouvait donc rester candidate, même après écriture CPU ou remappage d'un
alias. Sur PS5, ces états imposent maintenant le même **repli sûr vers
`UpdateRawImage`** pour l'adresse entière. Le chemin accéléré mono-parcours
reste disponible après rafraîchissement de tous les alias. La comparaison
C++ source-extrait `-O0`/`-O2` exige échec de l'ancien garde et succès
du nouveau, y compris avec un alias sale sans vue. Le desktop conserve
son comportement. Aucun résultat de fraîcheur HUD ni de FPS **console**
n'est revendiqué ; le correctif peut ajouter des uploads quand des alias
sales coexistent avec un framebuffer GPU plus récent, à qualifier en jeu.


## F07 P0.3 — compute descriptor-buffer reuse, 28 octobre

La source compute allouait un nouveau bloc de descripteurs à **chaque** dispatch, même à contenu identique. PS5 réutilise maintenant le précédent offset/chunk seulement si son contenu, sa taille et la génération du ring correspondent ; `TouchFrame` conserve la durée de vie de la soumission. Le contenu est comparé après acquisition des caches, avec capacité réservée avant les deux mutex. Un changement de valeur/génération ou un échec d'allocation conserve la voie normale. La prévalidation fait un `Finish` anticipé seulement en cas de nouvelle allocation **garantie** ; une modification non prévisible suit l'ancien fallback. Desktop inchangé. Témoin source-extrait C++ O0/O2 : réutilisation native, desktop original, échec attendu du chemin précédent et reprise après allocation refusée. Aucun gain FC27 sur console revendiqué.

### F07 — relevé matériel FC27, 1er novembre 2026 (diagnostic détaillé)

Sur le binaire **`6271928eb7b5d50687fccc730ae706986f3d6108`**, FW13.60, 89 fenêtres de `heap(20261101-071933).log` totalisent 13 060 frames, 129 retards >50 ms et 6 >500 ms (pic 617,308 ms). Les **359 shaders froids uniques** (304 graphics, 55 compute) totalisent 2 513,541 ms de CPU, dont **2 083,282 ms en IR (82,9 %)**. Les 89 mesures JIT rapportent 0 ms ; les attentes de cache cumulent 1 098,514 ms. Ces durées de fenêtre ne se convertissent pas en coût d'une frame et les événements shader ne contiennent pas de frame ID. **P0.1 reste une cible mesurée**, mais les gels de présentation/IPC ne sont pas attribués ; ne pas déclarer les 30 FPS stables. Le vendor plus récent a déjà porté le préchauffage global à 32 (ancien binaire : 8), sans qualification console sur ce relevé. Preuve détaillée et limites : [registre F07](F07_BATCH_EXECUTION_REGISTER.md#f07--trace-matérielle-fc27--coût-des-shaders-froids-1er-novembre-2026). Aucun changement moteur ou lancement natif par ce relevé.

### 21 novembre 2026 — FC27 NS1 : déduplication du budget des tableaux de textures (branche isolée)

- **Preuve spécifique titre** : `0100C49025D3E000`, étude `seedds/nxnative/dm/games/0100C49025D3E000/README.md` et `docs/reference/shaders.md` : le shader pixel `dc446d7f52c14ea6` utilise la table `c2[0x168+8*i]` et un sampler séparé `c2[0x570]`; l'amont signale aussi des shaders de skinning avec `<<4` perdu. Leur backend Metal/Ryujinx est différent du recompiler Eden/Vulkan, donc l'équivalence du bug n'est **pas** présumée.
- **Défaut autonome prouvé dans la source PS5 compilée** : `DynamicSampledTextureArrayCount` comptait chaque instruction d'échantillonnage dynamique, tandis que `Descriptors::Add(TextureDescriptor)` fusionne les instructions réutilisant une identité identique. Le budget partagé pouvait être divisé à tort puis imposer `UMin(..., count-1)` sur les indices de handles authentiques. Correction générale dans `vendor/encore-active/eden-shader/src/shader_recompiler/ir_opt/texture_pass.cpp` : compter les **identités distinctes** (type/depth, CBUF principal et secondaire, count, stride), sans changer l'ordre des lectures ni les limites Vulkan.
- **Provenance** : vendor correctif `f710080ff1c827c1ae3c5ee2a1e0a588264ff9bc`; vendor branche `908ba2928b8b7aca75b2baeaedeebc9fb21ad282` (inclut les deux correctifs de durée de vie builder antérieurs et l'alignement de tests existants); moteur gitlink mis à jour sur `94a577ec4917321e6261d0dc3a54c00966a6ec66`, branche `opt/ns1-fc27-runtime-20261121`. `main` inchangé.
- **Qualification** : témoin C++ d'identité/budget compilé et exécuté Clang/GCC × O0/O2 avec UBSan : **4/4 PASS** sur environnement hôte ; tests GitHub/CI complets, compilation native PS5, première image FC27 et correctifs visibles **non validés**. Ce correctif ne démontre **ni** la résolution des maillots **ni** des pauses de pipeline et ne justifie pas un test console isolé.
- **Écarts non confondus** : `GlobalMemoryToStorageBufferPass::StorageOffset` soustrait le CBUF de l'adresse calculée sans supprimer le décalage `<<4`, donc le bug spécifique de nxnative ne se transpose pas directement ; les deux bindings Vulkan actifs gardent `secondary_cbuf_offset` fixe pour le sampler séparé ; le RADV sélectionné déclare `dualSrcBlend=true`, `maxFragmentDualSrcAttachments=1`, et le SPIR-V publie les deux sorties à location 0 / index 0 et 1. Ces conformités source ne prouvent pas les pixels PS5.


### 21 novembre 2026 — FC27 NS1 : copie Vulkan du plan D32S8/D32

- **Retour nxnative examiné :** [copies du plan de profondeur EA SPORTS FC27](https://github.com/seedds/nxnative/blob/main/docs/reference/rendering.md#depth-plane-copies-between-depth-formats) — format D32+stencil vers profondeur D32 et sens inverse. Le chemin Vulkan Encore actif refusait les deux formats dans `ReinterpretImage`, et sa conversion largeur utilisait les 8 octets packed D32S8 au lieu des 4 octets du plan profondeur.
- **Correctif runtime général :** vendor [`9203bd8`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/9203bd82636e0d4e2c68d8fc169bdd7a1a11a5d0) copie via l'intermédiaire Vulkan existant uniquement le plan 32-bit DEPTH, sans modifier le stencil et sans requalifier les autres mélanges de formats. [`f93d595`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/f93d595495bb7a029040fb574cb977e8283a2971) alloue le scratch à 4 B/texel sur ces deux transferts (1920×1080 : 8 294 400 octets utiles au lieu de 16 588 800 lorsque la destination est packed D32S8).
- **Chaîne source :** moteur gitlink [`825ab577`](https://github.com/niakw/ProsperoEden-Encore/commit/825ab5779d30f1c26833c49c3da850c5d2d11edb) → vendor `f93d595`. `tools/prepare-vulkan-port.py` contient trois deltas stricts de reconstruction et les témoins source coordonnée/region/aspect existants ont été étendus ; contrôle de concordance exacte des trois blocs C++ passé. Test numérique autonome Clang C++20 ASan/UBSan de taille scratch passé. **Aucun run complet de ces témoins, compilation native Vulkan, CI, build PS5 ou comparaison de pixels FC27 exécuté ici.** Les maillots, textures, HUD et pauses longues restent des symptômes ouverts ; pas de gain FC27 mesuré.

### 21 novembre 2026 — FC27 : mesure réelle des pauses et garde DMA image GPU-22 (branche NS1 isolée)

- **Source console de référence, non retestée :** `heap(20261120-231706).log` et `boot-trace(20261120-231706).txt`, binaire `98ef8a8ec7329a769cb0598c74dc04cf43b95e1d` (**antérieur** au couple NS1 actuel). Le journal contient deux sessions, **700** lignes `EDEN_VULKAN_SHADER_MISS` et **45** `EDEN_VULKAN_PIPELINE_WAIT`, dont une attente graphics de **241,576 ms** (`wait_ns=241575616`, `usable=1`). Des premières traductions shader ont atteint environ **188,54 ms**, et des fenêtres de 5 s montrent des intervalles maximaux de **639,350**, **716,387** et **641,039 ms**. D'autres fenêtres restent à 30 FPS avec un pire intervalle autour de 33–35 ms. **Les longues pauses sont avérées et ne se résument pas au FPS moyen.** Les métriques ne démontrent pas que toutes les pauses ont une cause unique ; plusieurs fenêtres lentes ne comptent pas de nouveau shader. Les politiques workers (souvent un seul worker shader confirmé sur le masque secondaire) et le préwarm 32 déjà actifs ne doivent pas être augmentés sans preuve CPU/GPU supplémentaire.
- **Correctif C++ générique nouveau, GPU-22 :** [vendor `5ec4f2b`](https://github.com/niakw/Prospero.Eden-Encore-vendor/commit/5ec4f2b00b4d2b6bed1e226abd244871beb3fd48) sélectionné par `headless/vulkan.cmake` : le transfert DMA accéléré buffer↔image ne peut plus traduire une plage GMMU **non contiguë** comme un seul `BufferCache::ObtainBuffer` physique. `AccelerateDMA` suit le **canal courant** via référence au pointeur rasterizer ; refus précoce avant lookup image et effets de bord, retour au fallback MaxwellDMA page-aware. [Moteur gitlink `6199ccb`](https://github.com/niakw/ProsperoEden-Encore/commit/6199ccb30c244f8e156825b0858b069cde082654).
- **Qualification** : 10 vérifications de source/provenance passées, différentiel image-méthode exact de 601 caractères contre le miroir historique, recette de reconstruction à cinq deltas ; test du fichier `tools/check-ps5-f07-dma-image-prelock-span-host.py` étendu aux deux directions et au rebind. Modèle C++20 indépendant Clang/ASan/UBSan : PASS. **Pas d'exécution des oracles complets du dépôt, pas de compilation native PS5, CI finale, ELF ni pixels/frametimes FC27 du nouveau couple SHAs.** L'issue SH-13 (shader/pipeline stalls), les maillots, le HUD et la pause manette restent **ouverts**.


### 2026-11-24 — AM observer lifetime and stabilization host gates

- Vendor `b5c6f089a6aecd321d08a40238f3cd502f505b26`, engine integration `816624a9acfb4dfe10d526e3210a0ec2f87b91fb`: shared AM observer retains the applet and exact KProcess across asynchronous wait; stale signals cannot mutate replacement processes; null waits are guarded. Eden upstream PR #4709 is relevant to the lifetime defect. This is not yet proof of the FC27 exit-crash root cause.
- Isolated C++ lifetime model passed Clang O0/O2 with ASan/UBSan; not a full emulator compile or console test. Final FC27/P0 host gate passed on engine `c0ea4f06d7e846bf80dc1dc167a3f01cdd40fb52` with the same vendor. Vulkan reconstruction passed; further host gates were under repair/revalidation. No native PS5 build triggered. Six-lot closure and FC27 hardware qualification remain open.

### 2026-11-24 — active renderer stabilization (lots 5/6)

- Engine `11fb79d83f02f9e68680d1c33f84d9810d27f6bd`: host renderer handoff fixture now mirrors `game_frame_presents`, seeds reused slots and asserts reset to one. Prior Fast Gate job 138153131530 failed because the fixture lacked this field.
- Engine `1abdce4770f46d679a1f1dc3db35ce2453e9b346`, vendor `b5c6f089a6aecd321d08a40238f3cd502f505b26`: CMake selects `headless/vulkan_renderer_r08.cpp`; LSFG uses the same generation-mode snapshot as the other generators. Destructor drains the independent presenter after the scheduler and before session destruction/device idle; presenter exceptions are recorded via the existing GPU failure path. This does not establish the console crash root cause. Existing wiring checks assert selection and ordering.
- Preflight audit job 138155307794 failed on a known GPU dirty-manager blob because the exact vendor cohort list ended at 887bf44. Compared 887bf44..b5c6f089: only shader drain, AM lifetime and tests changed; admit the three exact successors while preserving all owner hashes and historical receipts. Revalidation pending. R457 run 45306991419 passed on engine 99a21e9c, same vendor. No native PS5 build or console test triggered; all six lots remain open pending qualification.

### 2026-11-24 — NS1 parallel shader retry and host gate repair (lot 1)

- Active vendor `dc9f5f95b1f784bb358d6480e53de7247d61d777`, engine integration `9dc91cfc4e0f166f54b4b955e13b9bc1bd60df2f`: separate parallel environments, drain accepted jobs on exceptional exit, retry snapshot read/allocation failure once on untouched serial environments and serialize the successful environment. NS2 translation path unchanged. Prior source receipts reconstructed byte-for-byte; historical hashes unchanged.
- Engine `2388e1e11562f183a694b076fb75d6016756fa03`: repair dirty-memory test anchor ordering, SM exact owner cohort, launcher helper extraction and preflight whitespace. Engine `642e556a7df2e79f08e65b2eec9fcf8efa18b735`: retain exact shader retry reconstruction in both native and generated source oracles. Source-extracted retry caller host witness covers successful parallel/serial, failed parallel, copy allocation refusal and unrelated exception propagation; execution remains pending.
- GitHub run 45308862936 (Final FC27/P0), 45308862867 (R457 NS1/NS2), 45308862949 (NS2 baseline), vendor 45308859614 (CPU-write readback race) completed successfully for the new vendor. Fast Gate 45308973193 failed on pre-retry generator block anchor, fixed in 642e556a; latest gates still require revalidation. No native PS5 build or console validation. Six-lot closure remains open; no FPS, texture, HUD, pause or exit-crash improvement asserted.

- Additional runtime correction: vendor `a441295022b23834f8531c54d2b0965f84023278` gates all Maxwell register reads for snapshot preparation behind live parallel translation admission. Disk prewarm uses FileEnvironment and explicitly passes build_in_parallel=false, so prior unconditional register reads could dereference an absent/stale channel. No change to admitted live snapshot content; NS1/NS2 serial prewarm no longer needs this live state. Source exact reverse updated. No console or native build validation.

### 2026-11-24 — Vulkan submit callback lifetime (lot 6)

- Vendor `7c5d5220dd4df4a531418458ab623ef86c41348c`: the active PS5 scheduler replaces `on_submit` under the same `execution_mutex` that protects worker execution. Renderer construction/teardown are its only registration owners; the worker can no longer invoke a concurrently replaced `std::function`. No additional lock per submission. Exact generator parity and historical reverse receipt retained; existing worker host test extended for registration blocking. Native build, CI and console outcome not yet qualified. This is not proof that the FC27 exit crash is resolved.

### 2026-11-24 — native disk prewarm worker exception handoff (lot 1/6)

- Vendor `44540549ee9a65eb8078e271f43ccded0e8e984f`: the active bounded prewarm jobs capture their first exception under the existing state mutex and relay it on the loading owner only after the non-cancelling drain. Neither NS1 nor NS2 may terminate the process from an escaping prewarm worker exception; the failed load is not advertised as successful. No new queue, hot-path lock or draw policy. Host/source and console qualification tracked separately.

### 2026-11-24 — renderer shutdown ownership (source)

- Active R08 renderer: drain the recording worker before the last synchronous submission, drain the independent presenter, check the actual device-idle result before releasing FSR3/Mihawk sessions. On an exception without quiescence proof, latch the cause and retain the existing fail-closed policy. No gameplay-path wait added.
- Outstanding: a failure of the final submitted tick can still strand the timeline waiter; complete recoverable shutdown after fatal GPU failure requires failure-aware semaphore and fence-worker handling. No assertion of successful PS5 exit or native build.

### 2026-11-24 — shared native fatal GPU wait propagation

- Select the full native master semaphore TU and matched generic/Vulkan fence headers in `headless/vulkan.cmake`, removing the pristine master semaphore TU from the native source list. Preserve exact original Eden sources and the pinned vendor gitlink.
- A pending timeline or fallback fence wait observes the persistent failure latch. The polling interval is not a GPU execution deadline. Failed host fence waits neither reset/recycle a pending fence nor advance the completed tick. Keep the pending fence owned by the queue until safe teardown.
- Forced guest-fence waits own their callback completion state; a worker failure propagates without a dangling stack callback. Queue publication unlocks on exceptions, the worker reports fatal errors, and Vulkan stops the fence worker before derived destruction. Source-extracted ASan/UBSan witness is wired into existing CI. Console behavior is not qualified; no native build requested.

- Fence-emulation submission allocates its queue node before calling Vulkan and latches a rejected submit under the same queue mutex. The fallback completion CV wakes immediately on real tick completion (10 ms polling is only for observing an unrelated fatal latch). No fabricated GPU completion or fence reuse after an error.

- Native scheduler now destroys all remaining command captures after exceptional execution, observes fatal state before further dispatch and bounds the missed-notify window without reversing queue/execution locks. Native presenter checks discarded-frame submits and present-fence waits, observes external fatal state when the free queue is empty and joins before member destruction. The six selected native owners are classified separately from the immutable F07 catalogue. Fatal device retirement remains distinct from propagation; no native build or console qualification.

- Device-lost teardown: stop fence callbacks, scheduler and independent presenter in producer order before calling `vkDeviceWaitIdle`. Only success or device lost authorizes resource retirement (Vulkan Lost Device: https://docs.vulkan.org/spec/latest/chapters/devsandqueues.html#devsandqueues-lost-device). Never mark failed guest work as complete. Unexecuted command captures and retained deleted buffers are released only after retirement proof. All remaining owner lifetimes and real console recovery still require native qualification. No native build requested.

### 2026-11-24 — Selected NS1 TextureCache HUD parity

- Vendor `d63d82dfb9c2afbacac4c9dc1491f743fb083d52`: four reviewed hunks in the PS5-selected `ns2-astc` header: missing sampler recovery, valid-to-NULL generation publication, zero-view retirement guards for channel views and framebuffers. No new synchronization policy.
- NS1 host mock O0/O2 UBSan: 2,000 missing sampler cases recovered; 1,000 remap-generation misses eliminated; 512,000 empty retirement scan visits and 1,000 mock flushes eliminated. Counts are synthetic, not FC27 event frequency or FPS.
- Existing texture/mapping/retirement/F03 source-extraction guards now read the selected header. Historical vendor TIR audit reverses the exact four hunks on its audit copy only. Native PS5 and guest HUD freshness remain unverified.
- FC27 trace: Options-to-Plus host edge between 163.56 and 168.72 s after first frame callback; 58,750 subsequent polls (~242.4 s). No guest NPad LIFO trace in those files. No evidence of guest consumption latency; no mapping changes.

### 2026-11-24 — Native R08 compositor layer retention (lots 3/5/6)

- CMake's shipping `headless/vulkan_blit_screen_r08.cpp` and matched header had missed vendor F07 C04 append-only layer retention. Integrate its bounded reuse in the actual PS5 owner; R08 also covers Anime4K Details/Soft/Denoise constructor extents. The active window adapter consumes exactly the active config count, so retained layers are not drawn.
- Finish the scheduler before draining the independent present queue, and check actual device idle before destroying resources. Clamp MaxExtraFrames to the actual allocated frame pool, not just the recreated swapchain count. No added per-frame global wait.
- Local C++20 O0/O2 UBSan model: 240 compositions alternating 1/3 layers, 239 hypothetical old global idle requests vs zero new; six filter resize cases, 88 pool-capacity pairs, failure retains previous layer owners. The workload is synthetic NS1, not reconstructed FC27 layer events or real GPU performance. Existing C04 host witness now extracts the active engine source; native/console validation pending.
- Vendor synchronous page-protection witness updated to accept only reviewed TextureCache blobs and keep semantic guards. R437 audit reverses exact multi-channel buffer deletion delta; whitespace fixed. No new native build.

### 2026-11-24 — R08 loading and generated-frame callback publication

- Active R08 `PresentLoading()` and LSFG loop now dispatch the scheduler chunk containing the present callback directly after recording it; do not wait for a later guest draw/flush to publish the frame. No extra GPU submission is requested by `DispatchWork()` itself. Preserve real-frame FIFO and the single existing render flush. The local C++ mock of deferred scheduler callbacks passed O0/O2 UBSan for 1,000 loading sequences per optimization, with one flush each. Existing host handoff test adds source-extracted loading/LSFG tails; CI and native PS5 outcome pending. No claim that the previous FC27 gameplay pauses were caused by loading publication.


### 24/11 — retest PS5 ee5d6d57 : P0 sortie + P1 cache chaud
- Title 0100C49025D3E000, source console ee5d6d57d7d433b8406d1411d348ca60d304e2eb : deux arrêts identiques « guest wait after device retirement » (eboot+0x42125), 3850/4120 MiB libres, aucun watchdog/accès mémoire invalide. Le correctif R24 de destruction après retraite est déjà intégré mais reste à qualifier sur console.
- Mesure détaillée : 10234 intervalles / 351,36 s, 29,13 FPS, 30 intervalles >100 ms, 3 >500 ms, maximum 619,819 ms ; la contention BufferCache n'explique pas toutes les pauses. Préchargement chaud 128/650 enregistrements, 2413 ms. 242 marqueurs de compilation en jeu.
- Vendor `7e3565e51c6ee048a040796b63a144a2e9354c9d` : LoadDiskResources sélectionne les clés complètes compute/graphics distinctes les plus récentes, au lieu de dépenser le quota 128 en doublons d'enregistrements append-only. Pas de changement de quota, clés, ordre des draws, fences ni invalidations. Test hôte extrait du bloc actif (clés typées, remplacement dernier, éviction, jobs move-only) intégré ; CI et bénéfice console à confirmer. Aucun build PS5 lancé.

- FC27 BufferCache native successor `752b92033610b294a36254d5747c317aca51c1d5`: one-pass retirement of completed overlapping GPU downloads (Lichii range_sets.inc), preserving zero-count callback order and positive reference counts. Restore both move-assignment return references, self-move safety and valid empty moved-from owners following Lichii 8cd5c6a44b. Local Boost.ICL differential model, Clang C++20 O0/O2 ASan/UBSan: 100,000 operations per build, identical maps and callback sequences. Existing vendor host witness reverses only the five new hunks. No full native compile, FC27 performance or hardware claim. No PS5 build requested.

- FC27 shader-cache reader `1b5256d72072e05a62fb734bc9ef790fc81c1573`: selected CMake shader_environment.cpp includes the maintained reader. A caught std::bad_alloc during deserialization or prewarm callback previously truncated the valid suffix as though it were damaged; retain the complete file on allocation failure. Exact source blob 5d652ca -> 4ae7312; isolated C++20 source fixture O0/O2 ASan/UBSan passed six injected failures with byte-identical cache and successful retry, while the old reader failed. Corrupt-tail repair and stop remain unchanged. No evidence that FC27 had this particular allocation failure in the last session; no native or hardware performance qualification. No PS5 build requested.

- FC27 disk graphics prewarm vendor `628d01bdc4368e9ad661d749515f788ef7c03802`: validate exact Maxwell stage order/count against the nonzero key slots, then allocate all six guest program pointer slots (VertexA/B plus TC/TE/G/F), not five Vulkan stages. Eden mirror retains the historical five-pointer capacity. Local C++20 model using identical admission statements and actual Boost static_vector: 63 accepted nonempty masks, 375 malformed counts/orders rejected at each of O0/O2 ASan/UBSan; original capacity throws on six. No title-specific occurrence, full native compiler or hardware performance claim. No PS5 build requested.

- 24/11 FC27 — attribution du pire gel et lot BufferCache collecté : le log `crash-20261124-122139-heap(1).log` montre 242 shader misses mais une seule attente pipeline (22,612 µs). La fenêtre la plus lente atteint 619,819 ms ; sur ses 5,02685 s, les attentes de caches totalisent 381,169 ms, dont 307,979 ms BufferCache et 73,190 ms TextureCache, avec JIT nul et aucun draw-drop. Le runtime avait déjà le filtre `GPUDirtyMemoryManager::MayHavePending`, mais `OnCacheInvalidations` prenait encore BufferCache deux fois : une fois pour `ClaimCpuWrites`, puis une fois pour appliquer le batch. Vendor `191dd458c68de13f0f71659e3b4a9598af7de561` adapte Lichii `5e428570` / `f5edeab` : texture une fois, puis claim + toutes les écritures buffer sous une seule acquisition, puis shader, en conservant les filtres de pages Encore. Le test FC27 existant compile la méthode sélectionnée et exige désormais 1 acquisition buffer/1 texture par batch. Pas de gain FPS ni de résolution console revendiqué ; build PS5 non demandé.

- Vendor `b743e9c7ec9832832711fc0ea34e03a25c973557` est un successeur **test-only** de `191dd458c68de13f0f71659e3b4a9598af7de561` : runtime C++ inchangé (rasterizer `e4948333`). Le témoin historique de protection synchrone inverse explicitement le delta de batching avant de rejouer son reçu. Gitlink moteur synchronisé, sans build PS5.

- FC27 BufferCache UsageTracker vendor `4c8f72f8ba3db320af55cea0f53cac16366c3ea0` : le header PS5 réellement sélectionné conserve la granularité 64 octets qualifiée mais `Reset()` efface uniquement l’étendue de mots touchée depuis le reset précédent (`set_begin/set_end`), adaptation de Lichii 5e428570/7a5e5357. Le test exact-source conserve les 16 000 opérations oracle, les cas sous-64/page/multi-page/overflow et ajoute reset vide + extrêmes distants. Rasterizer/batching et ordre GPU inchangés ; bénéfice console non mesuré, build PS5 non demandé.

- FC27 collected invalidation preflight vendor `6affc4ad869a3eaab9d1bed1e65de8872d93363b`: `OnCacheInvalidations` décide désormais la participation TextureCache/BufferCache en un seul parcours monotone des ranges et s'arrête dès que les deux domaines sont connus. Rasterizer `fcd174ed`; verrouillage, ClaimCpuWrites, rechecks sous verrou et invalidation shader inchangés. Le reçu historique `4e10cd67` inverse ce delta puis le batching précédent. Aucun build PS5 ni gain console revendiqué.

- FC27/NS2 active TextureCache vendor `b92d4183cec69e65216162cf61e451eff643caa0`: CMake selects ns2-astc, which lacked the historical Vulkan readback batching and dirty rollback. Reinstate ordered 40-image/32 MiB batches, keep staging deferred until guest publication (including unwind), restore GPU dirty state on failure and reset traversal Picked flags on exceptions. Exact readback method copied from commit, local C++20 Clang O0/O2 ASan/UBSan: seven batch cases, five injected failure phases, ordered pixels and balanced staging lifetime. Traversal guard source-reviewed, not separately compiled. No title occurrence or FPS gain demonstrated. Native PS5 build not requested.

- 24/11 — FC27 selected TextureCache readback exception retirement, vendor `84d3b0398ae7db1618899815bc1f98894453fbf6`: in PS5-selected ns2-astc `DownloadMemory`, a failure after recording GPU readbacks now attempts `runtime.Finish()` before returning deferred staging to the pool; if retirement fails, staging stays deferred to prevent unsafe reuse. No additional wait on the success path. Host historical witnesses were updated for this exact delta. Native PS5 and real frame pacing **not validated**; no PS5 build requested.

- 24/11 — FC27 readback publication: vendor `1949a57c930d3ebd32bdd93093763ae22681a4a4` from `84d3b039`; selected `eden-core/src/video_core/buffer_cache/buffer_cache.h` adds a PS5-only `RangeSet::Intersects` fast path before constructing the temporary write-protection interval set. CPU-overlap downloads preserve the original subtraction and byte ownership. Existing CPU-write/readback host regression extended for disjoint, empty and protected spans; GPU/PS5 frametimes remain **unverified**, native build intentionally not triggered.

- 24/11 — **FC27 NS1, ID `0100C49025D3E000`, DMA block-linear 3D** : les logs PS5 du 24/11 à `+455.492s` montrent des appels répétés à `MaxwellDMA::CopyPitchToBlockLinear` refusés après les premières soumissions GPU invitées. Vendor `2ecccebce83cd169f1820d9c4674698f6353fa48` : autorisation des volumes/profondeurs de GOB que `SwizzleSubrect` sait parcourir, enveloppe complète 3D vérifiée en 64 bits avec budget de 64 Mio et vérification des lignes sources inter-tranches ; largeur de bloc non nulle/couche de destination non nulle toujours refusées. Test de conversion des tranches Z ajouté à la suite publique GOB existante (Clang/GCC ASan/UBSan). **Ne démontre pas que les appels du journal utilisaient cette géométrie, ni une amélioration FPS, une première frame, ou une validation console sur ce couple de SHAs.** Aucun build natif PS5 déclenché.

- 24/11 — **NS2 MaxwellDMA / pavage natif GOB** : Lichii `nx2` transmet `memory_manager.UsesNativeTiling()` aux transferts block-linear ; les mêmes API étaient déjà correctes dans `engine_upload` et le blitter, mais les neuf chemins actifs MaxwellDMA utilisaient encore le pavage NS1 implicite. Vendor `d40e212b2c8124225ff8d6adc06f459955e42a6a` : propagation du drapeau du canal NS2 authentifié à 9 conversions/remaps/alias, en conservant `false` pour NS1 et toutes les protections de tailles/mapping. Test hôte vendor R3 vert (comparaison des octets de pavage NS2, tranches Z, Clang/GCC ASan/UBSan). **Non qualifié sur PS5 : aucune première frame invitée ni gain de textures ou de FPS démontré.**

- 24/11 — **NS2 TextureCache central / GOB natif** : vendor `b3458252ec923444b3add94ff50a4a76e2bc4570` : les deux conversions `SwizzleTexture` / `UnswizzleTexture` de `encore-active/eden-core/src/video_core/texture_cache/util.cpp`, unité CMake active, utilisent maintenant `gpu_memory.UsesNativeTiling()` uniquement sur PS5 native. Le pavage NS1 et la signature desktop restent inchangés ; validation hôte R3 GOB Clang/GCC verte. Le moteur reprend le gitlink exact et les SHA arbres historiques sans prétendre une frame PS5 obtenue.

- 24/11 — **Fermi2D software nearest-neighbor NS1/NS2** : vendor `f3322eb09b8b4bbf1c589d1e96ff454cd5fb2c5d`, active blitter blob `6a18c9825936bd72b9919335ce5f8c2590183ab9`. Eden mirror and Lichii nx2 share the defective combined 32.32 X/Y addressing. Independent integer rows and exact remainder stepping of columns now drive both packed and float samplers. Local C++20 reproduction of the replacement helpers passed 20,736 geometries per O0/O2 ASan/UBSan build against an integer oracle; existing source-extraction witness extended. Native GOB flags, memory bounds and GPU ordering unchanged. No specific FC27 occurrence, FPS gain, native build or console qualification demonstrated.

- 24/11 — **FC27 NS1 Fermi2D / destination 3D `DST_LAYER`** : la capture console `crash-20261123-014819-eden_log.txt` contient 65 occurrences de `Unresolved Fermi2D volume-slice copy`, notamment une rafale à ~117,64 s après les avertissements `surface.cpp format=0`. Nouveau/Mesa `nv50_surface.c` distingue le cas matériel : une destination depth-tiled 3D conserve son adresse de base et sélectionne Z par `DST_LAYER`, tandis qu'une source depth-tiled 3D n'est pas admise dans ce chemin 2D. Vendor `bc94e99cbedd19b3f6bc75aff02a9b5b914d5189` ajoute donc un overload explicite `origin_z` en conservant l'ancienne ABI z=0, et l'utilise uniquement pour une destination block-linear 3D avec `block_depth>0`, `0<layer<depth`, source layer 0 et clip désactivé. Les sources block-linear non-zéro, arrays block-linear 2D et géométries ambiguës restent refusés. Le témoin R3 exact-source valide les tranches non-zéro en pavage NS1 et NS2 ; CI vendor R3/qualité verte. **Le journal ancien ne donne pas les registres de chaque refus : occurrence FC27 du sous-cas corrigé et bénéfice visuel/FPS restent à confirmer sur PS5. Aucun build natif lancé.**

- 24/11 — **FC27 NS1 / vertex-attribute texture handles, index-buffer hotpath** : la chaîne de fidélité des maillots conserve `CollectAttributeHandleRuns` sous `buffer_cache.mutex` + `texture_cache.mutex`, car le chemin PS5 appelle `GPU().OnCPUWrite` avant le `memcpy` invité ; déplacer le scan hors verrou pourrait donc lire des index/attributs en course avec le CPU. Vendor `f337bb8c0484fef5b9a2d763b9775566ff797eef`, rasterizer actif `f79943f596b8a95cdcb05ce74a964a2141ae10ac` : PS5 NS1 précharge au plus 256 octets d'index uniquement si toute la plage est déjà mappée, puis décode les index échantillonnés depuis ce scratch sous le même verrou. Canaux NS2 authentifiés et plages non entièrement mappées conservent les lectures unitaires historiques. Modèle d'équivalence hôte O0/O2 UBSan sur index 8/16/32 bits ; cas synthétique 4 096 index 32 bits : 1 365 lectures bloc théoriques → 64 (63 préchargements + 1 lecture unitaire conservatrice pour le triangle partiel final). Les CI vendor qualité, page-protection synchrone et course CPU-write/readback sont vertes sur ce SHA ; les workflows dédiés R23/MSAA ne sont pas des triggers push-main. **Aucun gain FPS, aucune fidélité maillot console ni build PS5 revendiqués.**

- 24/11 — **Qualification exacte du batch d'index** : vendor `da339b1393d1386bc6af667d243e97860a40d096` est un successeur test-only de `f337bb8c` ; runtime C++ identique. Le harness R23 compile désormais le scratch natif (`u8`) et exerce aussi les index 8/16/32 bits, le repli non mappé et le chemin NS2 inchangé. L'oracle 4 096 index est corrigé à **64** lectures bloc. Aucun gain console supplémentaire revendiqué.

- 25/11 — **MaxwellDMA 3D GOB, lecture/écriture par tranche Z (runtime actif)** : les deux fallbacks logiciels `CopyPitchToBlockLinear` et `CopyBlockLinearToPitch` utilisent désormais l'overload `origin_z` déjà qualifié du décodeur GOB pour les volumes depth-tiled (`block_depth > 0`, `depth > 1`, `layer < depth`), y compris pour les alias GPU/CPU. Les tableaux 2D block-linear et largeurs GOB non prises en charge restent refusés. Le contrôle de borne logicielle conserve 64 Mio, la taille est calculée sur le volume complet, et les lignes écrites ne peuvent franchir la dernière tranche Z. Vendor `94d352bdc9b2ee8e6ea0881d85f4673585b98bf4`, source `maxwell_dma.cpp` blob `a2979cc01cdd7679e71af373d187d08302355b9b`, contrat actif `tests/ns2_native_tiling_activation_source.py` blob `d887e9d21d5a2bc6427948f7075a340e651a4344`. Tests hôtes décodeur R3, qualité et dépendances vendor verts ; build natif PS5 non déclenché. Les anciens 129 refus `Unsupported destination block-linear DMA geometry` dans la capture FC27 ne donnent pas les registres des surfaces : ne **pas** les déclarer réparés avant comparaison console même scène/réglages/cache et couple exact de SHAs.

- 25/11 — **MaxwellDMA 3D GOB : troisième voie complète (block-linear → block-linear)**. Le lot vendor `be9e46213070e5cb57a7dbd8a184ffb480106b4f` étend le même contrôle de tranche Z aux deux surfaces. Le volume source et le volume destination ont chacun leur profondeur et leur offset Z explicitement bornés avant calcul des tailles GOB ; les copies passent par le scratch linéaire borné avant écriture destination. Les arrays 2D sans vrai depth tiling, le bloc GOB largeur non nulle et les régions non mappées restent refusés. Source C++ active : blob `3eb6d0462cde2cdcef613b2bf89d74574c18ea01` ; témoin sélectionné `e66f3161c735a15eb5dac0c97afa1e741802cda9`. Les contrôles vendor R3/qualité/dépendances sont verts sur ce commit. **Pas de build ni de test console PS5** ; aucun statut de texture/maillot ou FPS « résolu » revendiqué.

- 25/11 — **MaxwellDMA B0B5 : volumes 3D avec remappage de composantes**. Le vendor `096761112103fac069b56a22c77f07492001e26e` ajoute la tranche Z explicite au chemin actif `CopyBlockLinearRemap()` : lecture source, lecture destination si `NO_WRITE` et écriture swizzle finale utilisent le même décodeur GOB déjà validé. L'intégralité des GOBs source/destination est prévalidée et bornée à **16 Mio**, avec capture de toutes les données avant la première écriture pour préserver les alias et toutes les couches non sélectionnées. Arrays 2D non depth-tiled toujours refusés. Source runtime `d083d3298b3fb11373d7a7fc164a42ba92bdb2b5`, témoin `b802bbaaa6bf98e4dc55cc5ec7c2c3581b13a117`. Contrôles vendor R3 et qualité verts ; tests hôtes du moteur et comparaison console restent distincts, aucun build PS5 lancé.

### 2026-11-26 — R457 : GPU worker 211 avant import NVDRV

Console moteur fe31b789b382 : MKW 0400C3F00006E000, Bananza 040074A01BF12000 et Pokopia 0400A3A01EE4C000 : GSV 434, worker 101 succès, puis 211 0xFA01, zéro soumission. L'ordre exact des ioctl NVDRV n'est pas tracé : hypothèse pré-import solide, non confirmée sur console. Lichii nx2 enregistre les mappings avant la création de l'AS puis les rejoue. Vendor 5e44c12abda7 : staging par VM enregistrée, replay GMMU avant publication, contrôle chevauchements/ownership, annulation/rollback. Vendor sélectionné a383ab6f52da989c2c5cd756e62165f0763e8e72. Test hôte source-extrait en qualification ; aucun build ni test PS5 du correctif. FC27 : HUD retardé malgré les entrées Options livrées ; 31 frames >100 ms sur le dernier log, aucun nouveau correctif HUD dans ce lot. Crash fermeture : correctif précédent d16f50dc4da4, non validé console.

- 26/11 — **PS5 GPU FIFO saturation / blocage CPU–GPU, runtime actif** : le worker PS5 `gpu_thread_quiet.cpp` utilise une SPSC 256. Un producteur attendait une case libre en détenant `write_lock`; la notification d’une commande bloquante terminée demandait ce même mutex, empêchant le prochain retrait FIFO. Vendor `aece4f82a123a7bd1f4046237a82a0faecbee450` : `completion_lock` séparé et libération de `write_lock` avant l’attente de fence, sans changer capacité, ordre des commandes ou publication release/acquire. Sources natives : quiet `e8279342f4a50a4f2eaa53355f1ed29a62bf5f9a`, header `ec56a3b284d628852342635ada045a907758c310` ; test de file saturée branché dans `check-native-gpu-queue-stop-fastpath-host.py`. Pas de build PS5 ni preuve que ce cas explique le HUD FC27, le chargement Z-A ou le premier draw NS2.


26/11 — **PS5 : retraite effective des fences forcées et dépendances GPFIFO explicites NS2**. `headless/vulkan.cmake` sélectionne `headless/fence_manager_ps5.h`, qui passait `WaitPendingFences(true)` par la politique ordinaire Fast/Immediate et pouvait exécuter son callback sans attendre le tick Vulkan réel, y compris avec une fence stub. Le chemin forcé demande désormais une fence réelle et retarde son callback indépendamment des réglages ; les fences ordinaires gardent la politique existante. Vendor `ca3fddeadc37eb1df96d00e5e1506299bef83d82` : le `dma_pusher.cpp` actif utilise ce drain uniquement pour les dépendances inter-listes explicites des channels NS2 authentifiés, au lieu d'un callback potentiellement immédiat. Le chemin NS1 des fences ordinaires n'est pas modifié. Référence backend `vk_fence_manager_cost.cpp::InnerFence::Queue/Wait` (flush puis tick). Les tests existants vérifient le contrat forcé et le réveil sur échec ; résultats CI/console non confirmés. Correction de cohérence, pas de gain de FPS ni de première frame revendiqués. Aucun build PS5 déclenché.


26/11 — **FC27/NS2 : readback synchrone multi-buffer borné par propriétaire**. Lichii nx2 `src/video_core/buffer_cache/buffer_cache.h::DownloadMemory` intersecte la requête avec chaque allocation. Le propriétaire actif Encore transmettait toute la plage à chaque buffer alors que le MemoryTracker et les intervalles GPU sont partagés. Le premier pouvait donc soustraire les plages des suivants et calculer un offset hors allocation. Vendor `f104b06916cf231504ff7f4919cd4a491e526668`, blob `0ecca19b38d4d40ce03e4f9392c5b6ef042e1e86` : intersection avant toute opération destructive, validation des 16 Gio de table physique, pas de modification de la protection CPU-write/readback ni des barrières. Modèle local avec le corps C++ corrigé : Clang/GCC O0/O2, UBSan, 8 514 géométries par exécution et cas limites, 4/4 PASS ; test source-extrait ajouté à la suite existante. CMake sélectionne le header actif ; pas de preuve que le sous-cas soit effectivement rencontré par FC27, aucun gain FPS/HUD revendiqué. CI et build PS5 non confirmés, aucun build déclenché.


26/11 — **FC27 / GC BufferCache : regroupement des readbacks synchrones natifs**. Lichii nx2 `src/video_core/buffer_cache/buffer_cache.h::RunGarbageCollector/DownloadBuffersMemory` groupe les buffers évincés derrière un seul Finish, alors que le propriétaire actif Encore faisait un Finish pour chaque buffer dirty. Vendor `105187759ed6b9d4ef1254d999fe4ca7263ad664` (blob `4577de4f63bc0393a1e14e89534d6f8aedf50d67`) : regroupement Vulkan PS5 par lot de 16 Mio de staging et 4 096 régions, paquets de 8 copies au maximum par même propriétaire ; seuils et limites LRU 32/64 inchangés. Planification sans effacer le suivi GPU, publication après Finish et protection des écritures CPU échantillonnée après l'attente. Un bad_alloc de staging conserve les buffers du lot ; l'échec de retraite est propagé. Un lot hors budget conserve le chemin individuel historique, dont les limites préexistantes ne sont pas corrigées. Desktop inchangé. Modèle local avec le corps C++ corrigé, caches et runtime simulés, Clang/GCC × O0/O2 × natif/desktop avec UBSan : 8/8 PASS, incluant 3 buffers sales/1 Finish, 3 buffers propres/0 Finish, allocation refusée et retry, échec GPU, protection CPU, séparation des lots, fallback et budgets LRU. Suite vendor existante étendue avec extraction du propriétaire. Aucun résultat CI, build natif ou gain de frametime console revendiqué ; occurrence exacte des GC dirty dans les pauses FC27 non attestée.


26/11 — **FC27 / première traduction graphique NS1 : participation du thread GPU propriétaire**. Le propriétaire actif `vk_pipeline_cache_cost.cpp` dispose déjà de deux workers de traduction et de snapshots TIC/CBUF immuables, mais déléguait tous les stages puis attendait. Le vendor `a82e561698e07f666be4c85973dc4304c0e37030` (blob `61450e8b8c5e76a59660649ed13941eb50e089cb`) exécute le dernier stage actif sur le thread propriétaire pendant que les précédents sont en file ; mêmes pools séparés, même capture d'exceptions, restauration du TLS de coût, drain RAII et ordre d'émission SPIR-V inchangés. Aucun nouveau worker, aucun changement du chemin NS2 ni du cache disque. Lichii nx2 confirme la stratégie de traduction parallèle, cette participation du propriétaire est une adaptation locale et non un backport exact. Modèle C++ indépendant du runtime compilé Clang/GCC O0/O2 UBSan : 4/4 PASS, 399 combinaisons masques/échecs par configuration, un handoff évité, chaque stage exécuté une fois et TLS restauré. Pas de mesure de durée de compilation réelle, de validation Vulkan ni de gain console revendiqué. CI et build PS5 non confirmés ; aucun build natif déclenché.


26/11 — **FC27 / R08 : séparation des ressources du compositeur et des slots de présentation.** Le propriétaire réellement sélectionné par `headless/vulkan.cmake` est `headless/vulkan_blit_screen_r08.cpp` (et `vulkan_present_manager_ps5.cpp` + `vk_present_manager_r08.h`), non le BlitScreen vendor. Une différence d'étendue d'un seul slot déclenchait `SetWindowAdaptPass`, l'effacement de toutes les couches et la remise à zéro d'image_index. De plus, le format de vue du slot n'était pas mémorisé, donc les slots suivants de même taille pouvaient conserver le format précédent après une transition. Désormais les changements de filtre, format global et nombre d'images seuls reconstruisent le compositeur ; chaque slot est recréé selon sa propre taille et ses formats image/vue, avec publication des formats après création réussie du framebuffer. Lichii nx2 `vk_blit_screen.cpp` vérifie aussi séparément les deux formats. Les réservations synthétiques ignorent un slot de format périmé. La vidange GPU existante est conservée avant destruction et mutualisée avec une éventuelle reconstruction des couches. Le témoin source-extrait existant est étendu aux trois slots, redimensionnement, changement de format et retour stable. Adaptation locale du propriétaire R08 ; pas de preuve d'occurrence exacte en match FC27, ni de gain HUD/FPS. CI et build PS5 non confirmés ; aucun build lancé. Vendor inchangé `a82e561698e07f666be4c85973dc4304c0e37030`.


26/11 — **FC27 / présentation accélérée : compatibilité de format de l’alias le plus récent.** `TryFindFramebufferImageView` des deux propriétaires maintenus (`ns2-astc` et `eden-vulkan/vulkan-cache`) choisissait l’image la plus récente à la même adresse sans vérifier la compatibilité avec le format de vue demandé. Lichii nx2 vérifie `IsViewCompatible` avant création de vue ; Encore conserve les refus de siblings sales/remappés/décodage, la sélection monotone et les égalités de ticks, puis refuse la vue incompatible avec les capacités réelles du runtime. Le repli raw historique est conservé sans promouvoir une image plus ancienne. Vendor `2ad69ee0c3eeff604134072db622f512292d7efa`, blobs `709ee61bc3a620654fa9c66eafa6482aab382d12` et `469092ca2a7348b6382d42823d4561e2e1890498`. Modèle C++ local Clang/GCC O0/O2 UBSan : 768 combinaisons de formats simulés, ordre et capacités par configuration, 4/4 PASS ; témoin source-extrait existant étendu. CMake et génération inspectés statiquement ; compilation native, contenu du fallback GPU/CPU, occurrence FC27 et gain HUD non attestés. Les CI moteur précédentes sont rouges sur des reçus historiques BufferCache et qualification du pin, non corrigés par ce lot. Aucun build PS5 déclenché.


26/11 — **FC27 / R24 : lecture cohérente du framebuffer brut.** Le compositeur actif `headless/vulkan_present_layer_r24.cpp` (sélection CMake native) lisait le pointeur de la première page sans readback des caches GPU et supposait contiguë toute la plage tuilée. Sur PS5, la voie raw vérifie maintenant `GetSpan`, utilise `RasterizerVulkan::FlushRegion` avant lecture de la plage contiguë, puis revalide le span. Le chemin fragmenté utilise `DeviceMemoryManager::ReadBlock`, qui appelle le même flush et parcourt les mappings réels ; les octets de pages absentes sont mis à zéro selon le contrat existant. Aucun scratch pleine image sur la voie contiguë, aucune modification des vues accélérées, des barrières d'upload, ni de la politique de format. Le cas première page absente conserve l'effacement existant. Lichii nx2 `present/layer.cpp` conserve une lecture directe similaire ; adaptation locale fondée sur les primitives natives Encore, non un backport. Modèle C++ local Clang/GCC O0/O2 UBSan : 4/4 PASS, 2 048 cas par configuration (bytes CPU/GPU, contiguïté, remap, page initiale absente). Le témoin F07 existant extrait le nouveau fragment ; CI, native et occurrence FC27 non attestées. Le repli peut attendre une vraie retraite GPU si pixels sales et allouer un scratch si fragmenté ; aucun gain FPS revendiqué. Vendor inchangé `2ad69ee0c3eeff604134072db622f512292d7efa`. Aucun build PS5 déclenché.


26/11 — **FC27 / texture alias : restauration du correctif de publication dans le propriétaire réellement sélectionné.** Le reçu `PS5_F07_ALIAS_COPY_COMMIT_ROLLBACK_2026-11-01.md` et le header shadow Vulkan prouvent que la publication du tick devait suivre les appels de copie. `headless/CMakeLists.txt` ajoute `ns2-astc/include` en BEFORE après `vulkan.cmake` ; le header effectif conservait pourtant la publication anticipée. Vendor `9fe18cf26cb08cea8bf0fad3eddac96e4a7fb2f3`, blob `bfd98bca9204d06da8a828c9dba6d8eab7bafb63` : déplacement exact de la publication tick/GpuModified après la boucle de copie sous PS5_NATIVE, desktop et ordre de copie inchangés. Lichii nx2 conserve une publication anticipée ; la protection est une restauration du correctif local et non un backport Lichii. Modèle C++ local (copie simulée, corps de décision transcrit) Clang/GCC O0/O2 UBSan : 6 144 scénarios par configuration ; 4 096 scénarios avec exception échouent avant, zéro après ; ordre et retry vérifiés. Le témoin F04 existant compile désormais aussi la méthode du header sélectionné, résultat CI non confirmé. Aucun gain FPS ni correction HUD prouvée console ; la protection ne couvre pas les rejets silencieux ou l’échec GPU post-enregistrement. Aucun build natif déclenché.


26/11 — **FC27/NS2 : restauration de la transaction de readback et des bornes d’upload dans le TextureCache sélectionné.** La sélection native CMake est `ns2-astc/include`, `IMPLEMENTS_ASYNC_DOWNLOADS=true` dans son `vk_texture_cache.h`. Les quatre méthodes `DownloadImageIntoBuffer`, `CommitAsyncFlushes`, `PopAsyncFlushes`, `UploadImageContents` conservaient les anciens chemins malgré les protections du shadow Vulkan déjà revues. Vendor `b1d53873f6db36ad410dc1cbbf0f541cf2d3bfc2`, blob `4076fb27d78e6be2893d6a09d3f9d5493e6bab59` : rollback DMA/handle deferred en cas d’échec, publication conjointe des deux files avec garde de débordement, consommation retryable (offsets locaux, conservation des handles et slots jusqu’au succès, libération d’un batch vide), lecture accélérée bornée à `MapSizeBytes(image)` et non à la capacité arrondie du staging. La projection desktop des quatre méthodes a été comparée exactement au propriétaire précédent ; pas de changement de comportement desktop ni timer importé. Le pool `FreeDeferred` conserve le tick GPU courant avant réutilisation. Lichii nx2 a une logique de niveaux/mips différente ; pas de backport aveugle. Les trois témoins F07 de readback visent maintenant le propriétaire sélectionné ; le témoin d’upload contrôle la parité et une capacité supérieure au payload. Modèle local de lecture (branche C++ reproduite, mémoire/staging simulés), Clang/GCC O0/O2 UBSan, native et desktop : 8/8 exécutions, 1 024 tailles chacune ; la branche native ne lit jamais le tail. Les tests complets des transactions et la compilation native restent à qualifier par CI ; aucune mesure PS5 ni gain FPS revendiqué. Aucun build natif lancé manuellement.


26/11 — **FC27/NS2 : GC du TextureCache sélectionné, readback invalide et comptabilité mémoire.** Le propriétaire effectif `ns2-astc/include` conservait un GC non protégé : allocation de staging nulle/courte ou régions de copie vides avant éviction, soustraction non saturante d’une estimation locale à une utilisation mémoire rééchantillonnée par le pilote, et âge soustrait avant seuil. Vendor `3096bafc0e95ddb7bce3a82a7ecbd9cdff29c970`, blob `85c2514267ca38fc0b88d1442a464cc0299aa2d8`. Protection PS5 : laisser l’image sale résidente si allocation/refus ou régions absentes ; vérifier le mapping avant tout download ; ne parcourir le LRU qu’après l’âge admissible ; saturer les deux débits mémoire (scaled et taille réelle/transcodée) à zéro. Les règles de pression, ordre DownloadMemory → Finish → SwizzleImage → éviction, retirement GPU et comportement desktop sont conservés. Lichii nx2 implémente un writeback asynchrone d’overlaps avec des contrats différents ; pas de transfert aveugle. Test local du corps GC reproduit depuis le blob et modèle LRU/mémoire : Clang/GCC -O0/-O2 UBSan, 8/8 exécutions, 3 088 cas par configuration native et 100 par desktop, soit 12 752 cas cumulés ; arithmétique saturante comprise. Témoin F07 existant étendu au propriétaire sélectionné. Ni driver réel, ni baisse FPS/frametime, ni NS2 boot validés. Le batching dirty GC, les BadOverlap et le coût de TickFrame restent distincts. Aucun build natif déclenché manuellement.


26/11 — **FC27/NS2 : regroupement borné des readbacks dirty GC du propriétaire sélectionné.** Vendor `618e2ed9d8428270b6d67e65061bf01e84fbfe36`, blob `ab226987e5e20829d156c8edb917fd4851cf478d`. Le propriétaire natif `ns2-astc/include` appelait Finish pour chaque image sale évincée. Adaptation du mécanisme déjà présent dans le cache Vulkan maintenu : prélecture d'un préfixe LRU de candidats indépendants (hors overlap, alias, sparse, remap, MSAA, rescale, régions vides), au plus 40 handles et 32 Mio de capacités arrondies ET de mappings réels. Le budget de visites et la projection saturante de pression bornent l'admission ; la publication guest et les évictions restent dans le Cleanup original et son ordre. Un lot de moins de deux candidats garde le repli individuel. Les réservations différées restent détenues jusqu'au readback et à l'écriture guest ; en cas d'exception, drainage avant libération, sinon conservation des réservations si la retraite GPU est indémontrable. Local : corps GC reproduit du blob + modèle C++ LRU/staging/driver, Clang/GCC O0/O2 UBSan natif et desktop, 8/8 configurations PASS (881 scénarios natifs et 249 desktop par configuration, 4 520 cumulés). Vingt images indépendantes éligibles : 1 Finish au lieu de 20 dans le modèle. OOM, mapping court, échec de commande/drainage, alias, chevauchement, seuil et plafond vérifiés. Témoin F07 existant adapté au nouveau repli et aux gardes. Pas de validation RADV/PS5, ni de mesure de latence FC27 ; le repli individuel reste nécessaire pour les candidats exclus. Aucun build PS5 déclenché.


26/11 — **FC27/NS2 : recherche de texture en un parcours et admission du readback GPU ordinaire.** Vendor `135400e67678dfd54f6a227ed26b86988d283e4f`, blob `014b8a25cf34391965f7f465c372e7673596e86b`. Le header effectivement sélectionné `ns2-astc/include` réutilise désormais les corps déjà revus du shadow Vulkan pour FindImage (sélection du premier tick maximal sans vector ni seconde lecture des slots ; early exit conservé) et PrepareDmaImage (suppression d'un second Touch LRU, déjà réalisé par PrepareImage). FindDMAImage conserve sa logique actuelle : le parcours effectif s'arrête au premier match et une modification de cette priorité ne serait pas une simple optimisation. Le DownloadMemory natif Vulkan refuse les readbacks sans région, de taille nulle ou avec handle/mapping invalide avant Record ; une réservation courte mais valide est rendue au pool avant exception, et les gardes existantes restaurent les flags GPU-dirty et drainent les commandes déjà enregistrées. Le chemin desktop des recherches reste identique. Tests locaux effectivement exécutés : corps FindImage et fragment d'admission copiés dans un modèle hôte, Clang/GCC O0/O2 UBSan avec/sans PS5_NATIVE, 8/8 exécutions, 2048 recherches et 96 admissions chacune (17152 cas cumulés). Témoin F07 FindImage redirigé sur le header sélectionné ; témoin batch existant étendu aux rejets et à la retraite (CI non encore exécutée). Le hash X8D24 oublié au lot GC précédent est également réconcilié sans retirer les assertions. BadOverlap : Lichii nx2 possède un suivi des plages écrites, ticks et writebacks différés absent de ce propriétaire ; aucun writeback aveugle ni pin permanent introduit. Ce risque reste ouvert. Les readbacks invalides remontent une exception, pas une récupération transparente du device. Pas de compilation PS5 ni preuve FPS/HUD/boot console.


26/11 — **FC27/NS2 : réconciliation du chemin draw, attachments clairsemés et feedback.** Vendor `ac6cd16bcb3caa2e88b86917d90fb9323e197e0a`, blob `655dcfc936c0157a5e5910942d44d1f21ff028d7`. Les méthodes `UpdateRenderTargets` et `CheckFeedbackLoop` du propriétaire natif `ns2-astc/include` sont désormais identiques aux méthodes déjà revues du shadow Vulkan. Sur un draw sans reselection, seules les vues présentes du masque sont préparées, ordre couleur puis profondeur conservé ; aucun saut du refresh des vues actives, ni modification du chemin dirty/full clear. Les comparaisons des vues et images couleur en feedback parcourent seulement les bits actifs et s'arrêtent au premier match. La décision de barrière, les serials et le cache des IDs restent inchangés. Projection desktop comparée octet pour octet aux deux méthodes précédentes, reverse exact du blob. Lichii nx2 utilise encore le parcours complet et une autre politique de barrière liée aux écritures profondeur ; pas de backport de cette politique. Test local réellement exécuté dans un modèle C++ transcrit des boucles, Clang/GCC O0/O2 UBSan -Wall -Wextra -Werror : 4/4 exécutions, 1024 cas de refresh et 98304 comparaisons feedback par exécution (397312 cas cumulés). Les deux témoins F07 existants extraient maintenant le propriétaire actif et vérifient la parité shadow ; CI non confirmée. Les anciens échecs Fast Gate (BufferCache DMA blob 4577de4f63bc0393a1e14e89534d6f8aedf50d67), SSBO, R457 et graphe final sont localisés aux assertions de provenance ; aucune qualification des étapes masquées par ces assertions. TickFrame natif dispose déjà d'un échantillon externe hors mutex, donc pas de reprise du throttling shadow sans analyser l'appelant. Aucun build PS5 ni résultat FPS/console.


26/11 — **FC27/NS2 : budget de parcours du GC TextureCache natif séparé du budget d'éviction.** Vendor `806252e96253489c18d11551bf2dcfd668502719`, blob `c0312be09d81afb0064479179db794d2648560b9`. Le propriétaire sélectionné `ns2-astc/include` facturait chaque visite à son plafond de 10/20/40, même quand les images étaient en décodage ou protégées par la politique de pression. Le shadow Vulkan possède déjà un budget distinct ; adaptation locale du Cleanup et du prefetch conservateur actif : visites bornées à 8192 par parcours, tentative facturée seulement après les exclusions (les readbacks invalides consomment toujours une tentative), reset à chaque passe, ordre LRU, seuils et retraite GPU inchangés. La voie desktop conserve le comptage de chaque visite. Modèle local C++ transcrit des décisions de Cleanup, GCC/Clang O0/O2 UBSan, natif/desktop, 8/8 exécutions après correction d'un avertissement de variable inutilisée dans le modèle desktop : 4608 cas générés par configuration, 36864 cumulés hors cas limites. Exemple 180 textures protégées puis 24 évictables : 0 vs 10 évictions en 10 vs 190 visites dans le modèle. Le prefetch n'a pas été compilé localement : témoins source et modèle Python ajoutés au test existant, CI à qualifier. Le plafond de visites peut augmenter le temps d'un parcours très défavorable ; aucun gain FPS ni démarrage NS2 attesté. TickFrame conserve l'échantillon commun hors mutex vérifié dans `encore-active/eden-vulkan/vulkan_rasterizer.cpp`. Les gates de provenance moteur restent rouges ; aucun build PS5 déclenché.


26/11 — **Qualification bloquée : reprise des reçus BufferCache et SSBO/R457, sans modification C++ ni repin.** Vendor `806252e96253489c18d11551bf2dcfd668502719`, arbre `dcf463b5cd23ca8fa4c7899c5efd8c8f75f5b869`. Les contrôles SSBO/R457 admettaient f104b069, 10518775 et a82e5616 sans entrée d'arbre correspondante ; les quatre arbres exacts (dont le pin actuel) sont renseignés, 26 clés d'admission = 26 clés d'arbre. Comparaison GitHub a82e5616→806252e9 : 8 commits, 4 fichiers modifiés, exclusivement les deux headers TextureCache et deux témoins. Les sources GPU worker, identité NVDRV, PTE/sparse, shader et allocation conservent leurs empreintes exactes ; les trois témoins shader ont évolué dans a82e5616 (réversion de la traduction du dernier stage sur copie historique) et leurs nouvelles empreintes sont contrôlées uniquement pour cette révision et le pin actuel. Fast Gate : réversion des corps RunGarbageCollector et DownloadMemory uniquement sur la copie d'audit, égalité intégrale vérifiée contre les blobs `0ecca19b38d4d40ce03e4f9392c5b6ef042e1e86` puis `24323ea00c4088d45d5357a6df5382a7447669ab` ; aucune modification des owners runtime. Les assertions historiques restent en place. Vérification locale limitée aux comparaisons de sources et d'arbres par API, pas d'exécution complète des scripts ni de compilation native. Le graphe final global reste à réconcilier ; les étapes postérieures aux assertions initiales peuvent révéler d'autres écarts. Aucun gain de jouabilité ni nouveau test console déclaré.


26/11 — **Qualification des correctifs accumulés : R457 vert, reprise du graphe et du preflight.** Moteur b63922cd, vendor `806252e96253489c18d11551bf2dcfd668502719` : R457 run 45813406661 success ; trois workflows vendor terminés verts. Fast Gate 45813406557 et Verify pinned 45813406596 franchissent l'ancienne empreinte BufferCache et échouent sur le shadow TextureCache 0078. La garde de compatibilité framebuffer (blob 469092ca) est inversée exclusivement sur la copie historique ; réversion vérifiée octet pour octet vers d3252c6e, puis assertions 0078 inchangées. Graphe final : diff GitHub de 45952eb6 à 806252e9 vérifié (16 commits, exactement 18 fichiers modifiés), arbre complet et 18 blobs contrôlés explicitement sur le pin actuel ; réutilisation des reçus du prédécesseur pour les autres owners, actual_vendor_pin conservé. Le checkout CI étant superficiel, pas de dépendance nouvelle à l'historique local. Preflight : correction des deux accolades fermantes manquantes signalées dans check_native_gpu_command_fetch_owner.py, empreinte GPU PTE 87eed0b2 inchangée vérifiée et admise dans check-eden-optimization-coverage.py. Aucun changement runtime, aucune qualification des étapes encore non exécutées. Build natif PS5 strictement gelé jusqu'à accord explicite utilisateur, même si toutes les gates deviennent vertes.


---

## Contrôle pré-console du 27/11/2026 — couple FC27/NS2 candidat

🟢 **2026-11-27 — contrôle source/contrat, pas validation console.** Couple contrôlé avant cette mise à jour documentaire : moteur `016841d49fa6da400fe1db0600c3820dadb5e2c4`, vendor/gitlink `57be62ed6bcc872a850676f92f55de92ace7a290`, `encore-overrides` `cfb46f7307e3d1f1c4daa70acaf540cfed78082a`. Le vendor final est un successeur de `806252e96253489c18d11551bf2dcfd668502719` (dernier test PS5 du 26/11) avec **26 commits** et conserve les propriétaires NS2 déjà sélectionnés ; les deux derniers changements runtime sont `60ff8dcaac` (fast-guards BufferCache) et `57be62ed6b` (UsageTracker idempotent entre resets).

**NS2 — couverture post-test contrôlée :** MKW conserve les correctifs VI2/GSV (image groups consécutifs, producer/layer transactionnel, disponibilité/rebind, format FP16/count, capacités 107/301/354 et allocation 229) ; Pokopia conserve le retirement strict des sémaphores/timestamps, le désappairage `SET_OBJECT(0)`, et le chemin GPFIFO déjà qualifié ; DK/Z-A conservent NRR v1/NRO, correctif JIT prelude, ownership StreamPlay/audio et le teardown GPU annulable. Le blocage de fermeture observé sur Pokopia a été localisé dans `gpu_core->NotifyShutdown()` / `gpu_thread.Stop()`; le runtime actuel annule les waits de fence pendant shutdown et découple le callback inter-list de la durée de vie du `DmaPusher` (`80468e0d` puis `8d3eaa48`). **Aucune de ces lignes ne prouve une première frame PS5.**

**FC27 — cause mesurée et correctifs actuels :** la capture `heap(20261126-163140).log` montre 121 fenêtres ; les 24 fenêtres <25 FPS ont environ **836 ms/5 s** d'attente BufferCache contre **104 ms/5 s** pour les 80 fenêtres >=29,8 FPS, avec corrélation FPS ↔ attente BufferCache d'environ **-0,807**. TextureCache est marginal sur cette mesure. Le vendor `60ff8dcaac` évite les mises à jour/bindings de stages vides ou inchangés sous la section critique ; `57be62ed6b` évite de retraverser les mêmes pages UsageTracker avant Reset tout en réarmant le cache après Reset. Pas de write-behind, pas de faux fence, pas de modification de contenu buffer/texture.

**Inconnues qui exigent la prochaine console :** premier GPFIFO et première frame réels par titre NS2 ; résultat précis des commandes GSV/VI2 si MKW bloque encore ; producteur d'un éventuel `pending_native_acquire` Pokopia ; boot réel DK/Z-A ; pour FC27 p50/p95/p99, pauses >100 ms, HUD/textures, latence pause, cadence et crash de fermeture dans la même scène/cache. Les divergences D-03/D-04/D-07 restent conditionnelles à une signature de log absente ; D-02 reste volontairement strict. **Compatibilité exhaustive NS2 non revendiquée.**

**Décision FC27 :** ce lot est suffisamment ciblé pour justifier un A/B console après qualification hôte, mais n'est pas déclaré bénéfique avant mesure. Les optimisations plus intrusives (direct pointer pour petites lectures GPU, relâchement du scope BufferCache/TextureCache, publication différée) sont volontairement écartées avant ce test afin de préserver fidélité HUD/textures et ordre mémoire.


---

### 27/11 — FC27 : nouvelle capture `e9a910cc` et candidat causal Lichii #1518

🟢 **2026-11-27 — capture console et métriques recalculées.** Le test FC27 est moteur `e9a910cc2eb527859905484dfdcb1dfd87daa5b9`, vendor `57be62ed6bcc872a850676f92f55de92ace7a290`. Sur **11 191 frames / ~381,3 s**, moyenne pondérée **29,35 FPS**, minimum fenêtre **22,277 FPS**, **27 frames >100 ms**, **7 >200 ms**, aucune >500 ms, pire frame **460,007 ms**. C'est une amélioration mesurable face à la capture précédente à 27,89 FPS / 41 frames >100 ms / pire 508,771 ms, mais la perception console reste insatisfaisante et le HUD/pause ne sont pas déclarés corrigés.

Les fenêtres de jeu dégradées restent associées à la pression BufferCache : par exemple frame 2716, 22,277 FPS, 5 288 contentions et 135,845 ms d'attente cache cumulée ; frame 7457, 26,126 FPS, 14 235 contentions et 364,246 ms. En revanche, les deux toutes premières fenêtres lentes (pire 451,505 puis 388,945 ms) n'ont que 0,585 puis 1,786 ms de cache wait ; elles sont proches de l'initialisation/premières utilisations et ne doivent pas être attribuées au même verrou. Les misses shader observés à cet endroit sont de l'ordre de ~0,1–1,9 ms chacun, les waits pipeline sous la milliseconde et le JIT mesuré nul : ils n'expliquent pas seuls les pics de ~400 ms.

🟢 **2026-11-27 — correctif runtime candidat contrôlé contre Lichii #1518 et le propriétaire PS5 sélectionné.** Le successor vendor `9d8b9c280a9907a9881abcc974a1fde248d73fec` reprend le principe de Lichii `2dad3dbec6a2b065e715f6dc2673e71a54e66986` : `RasterizerVulkan::OnCPUWrite` ne garde plus `buffer_cache.mutex` pendant les opérations de déprotection mémoire hôte. Les changements de mots/ownership restent sous le verrou ; seules les opérations **UNTRACK (-1)** sont collectées puis appliquées après sa libération ; les opérations de tracking (+1) restent immédiates. `DeviceMemoryManager::Unmap` attend les untracks différés de l'époque concernée avant recyclage du backing. Aucun flag runtime, aucun Title ID et aucun write-behind GPU ne sont ajoutés.

Ce candidat vise précisément le mécanisme vu dans les logs : le thread GPU doit entrer dans BufferCache avant les draws, alors qu'un guest CPU write pouvait tenir le même mutex pendant des appels de protection de pages. Il suit aussi les recommandations Khronos/AMD/NVIDIA déjà référencées dans ce tracker : réduire les sections critiques et les sérialisations CPU/GPU plutôt que rajouter des `WaitIdle` globaux. Les gates vendor de provenance/ABI et la QA source sont vertes après composition des deux deltas `word_manager.h`.

**Pause/HUD :** le log contient une publication `EDEN_NPAD_PLUS_LIFO` et le compteur `published_plus_edges` progresse ; cela prouve la publication dans la LIFO HLE, **pas la consommation immédiate par FC27 ni le rendu du menu**. La baisse de contention peut réduire le retard si le guest/render thread était affamé, mais la correction de pause/HUD reste à confirmer console.

**Statut : candidat P1 prêt pour A/B après qualification du couple exact ; aucune amélioration de gameplay attribuée au patch avant un nouveau test PS5.**


### 02/12 — FC27 / persistance du cache Vulkan natif : admission du résultat pilote

Vendor `70d2ef22ac5c1da171a55caa1cc25116d254755f` : `headless/vulkan.cmake` sélectionne le propriétaire canonique `encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp`. Le writer natif ignorait les deux `VkResult` de `vkGetPipelineCacheData` alors que les compilations peuvent modifier le cache entre requête de taille et lecture. Contrat Khronos : https://docs.vulkan.org/refpages/latest/refpages/source/vkGetPipelineCacheData.html . Rejeter une taille ou un résultat invalide (dont VK_INCOMPLETE), conserver le fichier précédent par le chemin d'échec atomique existant ; pas de verrou global GPU ni de retry immédiat, budget 512 Mio et branche desktop inchangés. Le témoin existant `ps5_driver_cache_header_host.py` compile aussi le writer exact avec pilote simulé (huit rejets, une sauvegarde complète, O0/O2) ; exécution CI à confirmer. Aucun résultat de performance, de build PS5, ni de démarrage NS2 attribué à cette correction ; le gain de réutilisation du cache et les stutters restent à mesurer sur console.

### 02/12 — BufferCache Vulkan : flux de sommets désactivés (FC27 / NS2)

Vendor `0573284d962e8d6194d91c2db94709e6d45621aa`, propriétaire `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h` (blob `f0b88ac587d103b4acc89cbe302dd074e075d19b`). Adaptation ciblée de Lichii #2215 (https://github.com/zortos293/Lichii/pull/2215, `de919f34f62473ce1338bfdfdb5195cdb6ac2bf4`) : le chemin Vulkan natif réinitialise le dirty flag d'un flux désactivé avant la traduction GPU, conserve le binding nul et la remise à jour par les registres de sommets. Aucun changement de fence, de politique de résidence ou de chemin OpenGL/desktop. Corps C++ candidat vérifié par empreinte FNV-1a 4763c23c puis exécuté avec fixture locale GCC/Clang O0/O2 UBSan, natif/non-natif : 8/8 configurations, réactivation 22 flux, grandes plages, adresses non mappées. Témoin existant étendu (exécution CI à confirmer). Les 2200 traductions évitées sur 100 draws sont un résultat du modèle, pas une mesure console. P0 NS2, contention FC27 et latence HUD restent ouverts ; aucun build PS5 déclenché.

### 02/12 — BufferCache : étendues SSBO et traductions invalides (P0)

Vendor `b61553fea5710d1a4dfe45d547f87816e78adb1a` (blob `1615de44aade39f5a01e03026ffc5b355e0160ed`), propriétaire canonique `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h` / `StorageBufferBinding`. Lichii #2535 (https://github.com/zortos293/Lichii/pull/2535) et son owner actuel confirment l'intérêt des tailles compute explicites et la saturation avant conversion de l'étendue mémoire. Encore honorait déjà le mot de taille mais tronquait le mapping avant sa validation. Une étendue de 4 Gio devenait zéro ; le témoin local reproduit l'échec d'une taille explicite de 64 Mio sur le corps antérieur (FNV-1a 37f9b137, GCC O2, assertion). Le corps candidat (831699c8) préserve la taille avant conversion, vérifie les deux traductions et rejette les débordements de l'étendue alignée et de l'arrondi physique. Le fallback historique 8 Mio reste inchangé. Fixture hôte avec frontière mémoire simulée GCC/Clang O0/O2 UBSan : 4/4 PASS. Test existant des slots graphiques étendu ; CI intégrale à confirmer. Ce défaut de calcul n'est pas encore relié aux traces MKW/DKB/Pokopia/Z-A ; aucun gain console revendiqué. Aucun build PS5 déclenché.

### 02/12 — P0/P1 Vulkan multi-range : saturation de la retraite au tick en cours

Vendor `97f7896341b41f76f7c61e89a7f246fe66d94ca9` : `encore-active/eden/src/video_core/renderer_vulkan/vk_multi_range_buffer_cost.cpp` et son header canonique ; sélection confirmée dans `headless/vulkan.cmake`. Comparaison Lichii #2517 (https://github.com/zortos293/Lichii/pull/2517) et scheduler actif `headless/vk_scheduler_ps5.h` : Wait(tick >= CurrentTick()) soumet le recording. La file fixe de 256 aliases pouvait donc forcer cette soumission pendant la préparation des bindings. Adaptation limitée à Encore : 256 entrées inline conservées comme seuil souple natif, stockage extensible réservé avant transfert de propriété, attente uniquement sur un tick déjà soumis ; libération toujours sur complétion réelle. Le moteur appelle aussi DrainRetired dans le véritable `headless/vk_buffer_cache_shutdown_ps5.cpp` à chaque TickFrame, même sans nouvelle liaison multi-range. Aucun changement de chemin desktop ni de seuil de rétention des buffers sources. Corps RetireEntry/DrainRetired vérifié par FNV-1a 498004a6 avant / 9651a67e après. Témoin local Boost et scheduler simulé : ancien code échoue à la saturation 300 retraits au même tick, candidat GCC/Clang O0/O2 UBSan natif/non-natif 8/8 PASS ; rétention jusqu'à complétion, attente autorisée sur tick antérieur, aucune soumission du tick courant par ce chemin. Test existant étendu, CI complète non encore validée. Limite : la file distincte RetainDeletedBuffer conserve son fallback Finish à saturation ; l'ensemble du problème #2517 et les blocages NS2 ne sont pas déclarés résolus. Aucun build PS5, aucun résultat gameplay.

### 02/12 — P0/P1 Vulkan : pression de retraite des buffers sources

Vendor `9e33297b75af208c3c3de6d8a8f5bd7c5a7beada` : `ns2_gpu_retirement_hold.h` (blob `a4a6978c9549b39938971fa8d84294c2e7012b4d`) et `vk_buffer_cache_cost.cpp`. Le moteur sélectionne réellement `headless/vk_buffer_cache_shutdown_ps5.cpp` ; méthode RetainDeletedBuffer identique dans les deux propriétaires, ancienne empreinte FNV-1a 648415c6, nouvelle b8b5f397. Suite à Lichii #2517 et au précédent correctif des aliases, la capacité 256 devient un seuil de pression : overflow seulement si toutes les allocations restantes appartiennent au tick courant ; sinon attente du plus ancien tick déjà soumis, jamais Finish durant l'admission. Collection des aliases achevés avant leurs sources, avec snapshot source conservateur ; aucun changement du fallback de teardown. Le test local de 300 propriétaires reproduit l'échec de l'ancien corps (GCC O2, assertion de non-soumission), candidat GCC/Clang O0/O2 UBSan 4/4 PASS, zéro libération prématurée dans le modèle ; test des ticks nuls/non monotones et pression antérieure. Le test existant est étendu aux vrais corps et à la comparaison des deux owners ; CI complète non encore validée. Les extensions de file consomment de la mémoire, la durée de vie GPU sur PS5 reste à valider et les blocages NS2/FC27 restent ouverts. Aucun build PS5 déclenché.

### 02/12 — P1 BufferCache : fusion cumulative des gros propriétaires propres

Vendor `b608f8435de7094cdcb16a2cd5fb15ffe0655d87` ; source active `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h` et déclaration R437 assortie, sélectionnées par `headless/CMakeLists.txt` ; accesseur sans modification d'ABI dans le LRU canonique, inclus depuis la racine active. Upstream [Lichii #1534 / 883fec0a](https://github.com/zortos293/Lichii/commit/883fec0a0bcd14df5520e8028f68fc5e5a9b1284) : croissance cumulative de buffers adjacents partageant une page, jusqu'à 3,5 Gio et ~2 FPS observés upstream (pas sur Encore). Adaptation native Vulkan conservatrice : couper seulement les propriétaires >=128 Mio partageant exactement au plus une page non vide avec la demande initiale, LRU antérieur à la frame, absence de données GPU modifiées dans le tracker et les ranges exactes, absence de téléchargements non committés, committés ou asynchrones. Eviction normale `DeleteBuffer` : marquage CPU pour reupload et rétention GPU existante, aucun nouveau `DownloadBufferMemory` ou `Finish` dans CreateBuffer. Les autres cas fusionnent comme avant, y compris les écritures GPU et la même frame. Pas de nouveau seuil configurable. Corps ResolveOverlaps FNV-1a candidat 05390c02 (précédent 10e20449) : modèle local GCC/Clang O0/O2 UBSan, profils natif/desktop 8/8 PASS ; cas propre, huit exclusions, deux propriétaires adjacents, GL, limites de stream. Dans le modèle 128 Mio + 4 Mio avec une page commune, 128 Mio de copie de l'ancien propriétaire évités, nouveau buffer 4 Mio au lieu de 131,9375 Mio. Pas de mesure de latence ou d'occupation réelle, ni d'attestation console ; des reuploads ultérieurs sont possibles, les propriétaires sales et la pression cumulée des files de retraite restent ouverts. Le test hôte existant extrait le corps actif et vérifie l'ordre de suppression ; CI complète non attestée. Aucun build PS5 déclenché.

### 02/12 — P0 BufferCache : publication du readback synchrone après restitution invitée

Vendor `eca2a001d4e4eb6d303624a0c662fc05eb561e8c` ; propriétaire C++ `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h`, sélection native R437 confirmée dans `headless/CMakeLists.txt`. `DownloadBufferMemory(Buffer&,DAddr,u64)` supprimait les bits GPU, plages exactes et téléchargements en attente avant allocation du staging ; la capture des écritures CPU précédait également `Finish`. Lichii (buffer_cache.h, blob 907da7eea685b1c2aa9e53ea1f798e41cbbff6a0) capture les écritures CPU après la retraite, et notre GC batch possède déjà un chemin de planification non destructive. Adaptation locale : ForEachDownloadRange(false), conservation des plages jusqu'au retour des copies et écritures, capture PendingCpuWriteRanges après Finish ou après chaque ImmediateDownload, publication finale par le même ForEachDownloadRangeAndClear/ClearDownload/Subtract. Cas sans transfert conserve l'effacement historique. Pas d'attente GPU supplémentaire, pas de changement de politique d'éviction ni de staging. Empreintes FNV-1a ancien 72a3326b, candidat f11a6ee0 ; ancien corps reproduit deux échecs (GCC O2 : perte des plages après bad_alloc, écrasement CPU tardif), candidat GCC/Clang O0/O2 UBSan 4/4 PASS, neuf scénarios avec mémoire, tracker et runtime simulés ; test existant `tests/fc27_cpu_write_download_race_host.py` étendu au corps actif. Le snapshot CPU reste un snapshot, pas une exclusion atomique de toutes les écritures ultérieures ; le chemin asynchrone et les très gros readbacks restent à qualifier séparément. Pas de preuve d'occurrence dans FC27/NS2, pas de nouveau build PS5, aucun résultat console ni gain FPS revendiqué. Parent moteur `83542ac499b785af7aa28993fece0ad80e955118` conservant le changement concurrent de cycle de vie hôte.

### 02/12 — P0 BufferCache : propriété indépendante des readbacks asynchrones

Vendor `7db5afe31b689b389088e782fe3e7306a428c48c` ; propriétaires actifs `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h` et `buffer_cache_base.h`, overlay R437 sélectionné par `headless/CMakeLists.txt`. [Lichii 15126fbd](https://github.com/zortos293/Lichii/commit/15126fbdc1518babdf9f13f772a9d8929142ce2a) démontre qu'une ancienne fence peut consommer le suivi d'une écriture GPU plus récente. Chez Encore `CommitAsyncFlushesHigh` effaçait aussi les plages committées avant allocation staging. Adaptation : un PendingDownload par fence non vide, copies normalisées et RangeSet propre, invalidation des anciens snapshots par ClearDownload (CPU/DMA) et MarkWrittenBuffer (GPU), consultation des nouveaux propriétaires dans ResolveOverlaps. Préallocation des métadonnées et du slot avant enregistrement, rollback des seuls slots provisoires en cas d'échec, retour du staging par FreeDeferredStagingBuffer (le pool Vulkan pose CurrentTick avant réutilisation), conservation de l'union des plages GPU ; même batching de huit régions et barrières. Pop écrit seulement les plages valides de sa fence avec PendingCpuWriteRanges, publie la retraite après restitution réussie, et conserve le lot si le retour des métadonnées échoue. FNV-1a des corps locaux exacts : Commit 65a9c1e9 -> cd65008b, Pop 98d9c425 -> 9e5954f4. Modèle local GCC O2 de l'ancien code : écrasement par ancienne fence avant nouveau commit et perte des plages engagées lors d'un bad_alloc reproduits. Candidat GCC/Clang O0/O2 UBSan 4/4 PASS : réécritures complètes/partielles, fence vide, CPU, allocation, copie/barrières, nouvelle tentative, restitution partiellement échouée. Runtime/RangeSet/mémoire simulés ; pas de validation GPU réelle, ni d'attestation console. Extension du test vendor existant et du témoin de croissance propre moteur. Pas de modification du protocole de fence global, de budget staging, ou du traitement des buffers sales ; aucune exclusion atomique CPU complète. Aucun build natif PS5 déclenché.

### 03/12 — P1 BufferCache : readback GC volumineux et fragmentés bornés

Vendor `e088b9f2f89539ce032679b74924d7c99225488d` ; source active `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h` (R437, sélection CMake native). Défaut local confirmé : RunGarbageCollector plafonnait le staging à 16 Mio et la liste à 4096 régions, mais son repli oversized appelait DownloadBufferMemory sans plafond, puis supprimait immédiatement le propriétaire. Recherche ciblée Lichii (dont b89963e, préserver l'étendue demandée) : aucun correctif directement transposable de ce repli dans les résultats consultés. Nouveau plan natif Vulkan : une seule fenêtre partielle par invocation GC, première plage GPU sale alignée sur DEVICE_PAGESIZE, au plus 16 Mio ; réduction de la fenêtre sur frontières de pages si l'alignement staging ou les régions dépassent les plafonds. Le même chemin de copie par huit régions et Finish est utilisé ; seule la fenêtre restituée est publiée, le propriétaire partiel reste enregistré, aucune suppression avant une passe complète. Les autres lots gardent leur fonctionnement. Le C++ candidat (FNV-1a db018a71, précédent 03f6b748) a été compilé localement GCC/Clang O0/O2 UBSan, natif/desktop, 8/8 PASS avec fixture extraite/reconstituée et runtime/RangeSet/LRU simulés : 17 Mio en 16+1, 128+32 Mio une fenêtre partielle par invocation, échecs allocation/retraite, 8192 régions en deux passes, zone sale décalée, anciens témoins LRU. Le test existant `tests/fc27_cpu_write_download_race_host.py` est étendu. Le plafond est par lot GC, pas un plafond global de staging, de temps de verrou ou de mémoire résidente ; un buffer de 128 Mio reste en mémoire pendant ses restitutions successives et le nombre total de waits sur plusieurs passes peut augmenter. Readback synchrone exigé par le guest et readback asynchrone de fence hors périmètre. Aucun gain console prouvé, aucun build natif déclenché. Parent moteur `54078677df9bde432734ed653dfd200fb72febfa`, parent vendor `0c5ce68c1bd2ba60370bd0812e43eecbaafabb99` : travaux concurrents hôtes FS/thread/DMA/Sysmix/pad conservés, blobs BufferCache/test identiques avant rebase.

### 03/12 — P1 BufferCache : étendues exactes des readbacks asynchrones

Vendor `49cc7d30e2e538779bb6ccba311423c9997ca2b6` ; source active `encore-active/eden/src/video_core/buffer_cache/buffer_cache.h`. Le tracker (`word_manager.h::ForEachModifiedRange`) restitue des pages entières, alors que `CommitAsyncFlushesHigh` parcourt des intervalles exacts engagés. Ancien corps : chaque intervalle pouvait recopier toutes les autres écritures de sa page et réadmettre des plages d'une fence antérieure. Le parcours des écritures GPU est désormais borné à l'intersection tracker / intervalle engagé / propriétaire buffer, avec garde d'intersection vide. Aucun changement de la publication des fences, des barrières, de la restitution CPU ou du rollback. Lichii consulté (b89963e concerne le chemin synchrone et non cette anomalie ; la fonction asynchrone consultée présente le même parcours page-granulaire). FNV-1a ancien cd65008b, candidat 2b18690b. Exécution locale des corps exacts avec tracker simulé arrondi à 64 octets : huit écritures disjointes de 4 octets passent de 64 copies / 4096 octets de staging à 8 copies / 512 octets ; GCC/Clang O0/O2 UBSan 4/4 PASS, anciens témoins et trois cas supplémentaires (fragmentation, fences adjacentes, recouvrement sur frontière de page). Fixture réelle extraite/reconstituée, pas de GPU natif. Extension du test existant `tests/fc27_cpu_write_download_race_host.py`. Le plafond global du staging asynchrone reste ouvert : ne pas différer une restitution au-delà de sa fence pour respecter arbitrairement un plafond. Aucun gain console prouvé, aucun build PS5 déclenché.

### 03/12 — P0 FenceManager : échec terminal avant mise en file

Moteur (ce commit), vendor inchangé `49cc7d30e2e538779bb6ccba311423c9997ca2b6`. Propriétaire sélectionné : `headless/fence_manager_ps5.h`, copié par `headless/vulkan.cmake` ; état fatal `headless/gpu_failure.h`. Lichii `src/video_core/fence_manager.h` consulté : son chemin de publication diffère, pas de transplantation de la politique de fences. Défaut Encore : CommitAsyncFlushes et CreateFence hors du try/catch dans SignalFence, SignalNativeFence, SignalNativeSyncPoint ; les caches peuvent avoir engagé des lots différents après exception. Le bloc fatal couvre maintenant l'engagement, la création et la publication ; les échecs TextureCache/BufferCache sont enregistrés sous les verrous des caches, Pop et Commit revérifient l'état fatal après acquisition, et QueryCache reste hors de ces verrous. Notification synchronisée avec le verrou de la file après déroulement des verrous de cache. Pas de nouvelle attente GPU, pas de modification de la politique normale, strict natif QueueFence -> publication -> IncrementGuest préservé. SignalSyncPoint ordinaire rejette une session déjà fatale, mais conserve sa politique d'incrément guest anticipé ; ce n'est pas un rollback général ni une annulation d'opérations déjà exécutées. Les lots partiellement engagés restent propriété de la session en échec, pas de réutilisation par une nouvelle fence. Tests locaux du header intégral (blob 862e72f221337ed88993aac5b7650451b0b3df9b) et de gpu_failure.h (8fc2bb5da01df0ce5d1392beea4225fc79715999), SHA Git comparés au candidat, GCC/Clang O0/O2 ASan+UBSan 4/4 PASS. Fixture backend simulé : 3 types de signaux x 5 points d'échec x 2 modes (30), 3 échecs de restitution x 2 modes (6), 2 parcours normaux, rejet d'une seconde tentative, absence de callback et incrément strict rejeté ; extension du test existant `tools/check-vulkan-worker-fatal-drain-host.py`. Pas de simulation exhaustive des interleavings ni de validation RADV/PS5. Aucun build natif déclenché. Aucun lien causal démontré avec les blocages NS2 actuels.

### 03/12 — P0 PipelineCache : durée de vie du cache pilote pendant l'optimisation optionnelle

Vendor `104dc7f5c86441e5d6d918d5d1a473e95b0e263b`. Propriétaires actifs `vk_pipeline_cache_cost.cpp`, `vk_graphics_pipeline.h` sous `encore-active/eden/src/video_core/renderer_vulkan` (staging natif CMake). La destruction inverse des membres plaçait `vulkan_pipeline_cache` avant `graphics_cache` ; le destructeur de PipelineCache drainait les builders obligatoires et la sérialisation mais pas VkPipelineOptimize, qui emprunte ce cache. Le principe upstream Lichii `499e2e4a562c1cf622616c0ae943e8f144bcb25c` (destruction explicite des propriétaires) est adapté : annuler tous les jobs optionnels après drainage des builders, puis vider graphics_cache et son pointeur courant tant que le cache pilote et ses dépendances vivent ; le destructeur existant attend les jobs déjà actifs. Sérialisation finale après retraite. Aucune attente supplémentaire dans le rendu, aucune modification du premier usage, aucune suppression de draw. Le renderer natif joint les producteurs de commandes et confirme la retraite du device avant destruction des membres. Les quatre blobs Vulkan ont été comparés avant/après les publications concurrentes NX/GSV et sont identiques. Test local compilé effectivement avec les trois corps exacts (FNV-1a destructeur cache candidat 97a1eb58, annulation 4fd72ce5, destructeur graphique 3f416f10) : GCC/Clang O0/O2 UBSan 4/4 PASS, six cas par configuration (0/1/16 jobs, sauvegarde activée/désactivée, entrée nulle, propriétaire sans optimisation). Témoin négatif ancien destructeur 0f9ec6bf : assertion pilote détruit avec jobs actifs, exit 134. Dépendances simulées, pas de GPU réel ; extension du test existant `tools/check-ps5-f07-optional-optimizer-backlog-host.py`. Ce défaut concerne la fermeture et la durée de vie, aucun lien causal établi avec l'attente FC27 de 4152,287 ms ni avec le démarrage NS2. Pas de nouveau build PS5, pas de gain console revendiqué.

### 03/12 — P1 cache pilote : résultat réel du checkpoint natif

Vendor `db3672a5db5ff5187c2d8152cf035a3823374c23` ; source active `encore-active/eden/src/video_core/renderer_vulkan/vk_pipeline_cache_cost.cpp` (sélection CMake _cost). Le writer natif conservait correctement l'ancien fichier lors d'une erreur mais absorbait celle-ci ; QueueVulkanPipelineCacheFlush interrogeait de nouveau le driver et ne relançait pas le checkpoint en cas de rejet non levant. Publication de la taille réellement installée après renommage réussi ; garde SaveReceipt transmet les rejets au flag atomique existant, quota restauré uniquement par propriétaire et cooldown conservé. Suppression du troisième vkGetPipelineCacheData (lecture de taille après save) au démarrage et en arrière-plan, uniquement natif. Pas de nouvelle attente, de verrou GPU ni de changement de politique desktop. Lichii consulté (249d889b concerne la durée de vie du callable, non applicable à notre passage rvalue) ; correction locale. Qualification locale exécutée GCC/Clang x O0/O2 x natif/desktop, 8/8 PASS, avec les deux corps C++ identiques aux empreintes FNV-1a 49889ab4 et b59be33f, pilote/worker simulés et vrais fichiers temporaires. Dix rejets (handle, taille, résultat lecture, budget, écriture/rename), récupération après délai, exception inconnue et rejet de file. Le snapshot natif réussi fait 1 requête taille + 1 lecture au lieu de 2 requêtes taille + 1 lecture. La taille retenue étant désormais celle du dernier fichier valide, un échec peut réarmer une tentative au délai existant calculé sur cette taille. Pas de garantie de gain FPS ou d'absence de concurrence interne RADV ; cause du gel 4152,287 ms non démontrée. Tests existants writer et flush étendus. Correction de la régression du témoin `check-ps5-f07-shader-cache-drain-host.py` (Fast Gate 46999423517, compilation native échouée après le précédent destructeur explicite) : map et pointeur propriétaire simulés ajoutés, annulation et ordre de destruction vérifiés ; fixture recompilée localement 8/8 PASS sur les mêmes configurations. Le journal de CI masque le diagnostic de compilation, amélioré dans le test. Les suites GitHub complètes restent à qualifier. Aucun build PS5 déclenché.

### 03/12 — P1 sauvegarde périodique du cache pilote : priorité aux compilations obligatoires

Vendor `e4322f40a41959d812bd5b0a3a8a5400159799dc` ; propriétaires actifs `vk_pipeline_cache_cost.cpp`, `vk_graphics_pipeline_cost.cpp` sous `encore-active/eden/src/video_core/renderer_vulkan`. La source Mesa épinglée `sources/ps5-mesa/src/vulkan/runtime/vk_pipeline_cache.c` (non remplacée par les overlays actifs) montre que `vk_common_GetPipelineCacheData` parcourt et sérialise les objets sous le verrou du cache, également utilisé par insertion/recherche des compilateurs. Référence API : https://docs.vulkan.org/refpages/latest/refpages/source/vkGetPipelineCacheData.html. Nouvelle admission côté worker de sérialisation périodique : si une compilation graphique/compute obligatoire est déjà signalée, abandonner seulement ce checkpoint optionnel, réarmer via le flag existant et conserver le quota/délai ; aucun sommeil du worker partagé avec les écritures d'environnements shader. Les compteurs de traduction/queue graphique couvrent désormais aussi fast-first désactivé ; préwarm synchrone et desktop inchangés. Persistance finale inchangée. Local : méthode d'ordonnancement exacte FNV ec4f7f92, writer 49889ab4 et fragment d'admission graphique 419e8b49 ; compilés GCC/Clang, O0/O2, natif/desktop, UBSan : 8/8 writer+ordonnanceur, 8/8 queue. Six scénarios de compilation déjà présente ou apparue entre mise en file et exécution : zéro lecture cache, reprise au cooldown ; tests précédents de sauvegarde/rejet également verts. Extension des témoins existants. Limites : admission opportuniste, pas exclusion mutuelle (nouveau build possible après le check), checkpoint peut être reporté jusqu'au prochain miss éligible voire fermeture, pas preuve du verrou détenteur lors du gel FC27 de 4152,287 ms. Ne pas augmenter le nombre de workers, ni verrouiller globalement les compilateurs sans preuve. Fast Gate précédente 47000721748 verte ; pas de build ni validation console nouvelle.

### 06/12 — P1 sauvegarde du cache pilote : valider avant staging, qualification du vrai propriétaire

Vendor `13e698d2d51b74826742e2a18e12178b08949fdd`. Comparaison Lichii `9be47e58` (#3025) et EglantinePS5 `75a552ff`. Le chemin natif Encore protégeait déjà le dernier fichier complet, limitait l'allocation à 512 Mio, armait failbit/badbit et refusait tout VK_INCOMPLETE ; ces acquis restent strictement conservés, sans recopier la politique upstream de sauvegarde partielle. Reprise dans `vk_pipeline_cache_cost.cpp` réellement sélectionné : requête/lecture et validation de l'en-tête (vendor/device/UUID/version) avant tout accès au fichier temporaire, nettoyage limité à un staging effectivement commencé, taille publiée uniquement après rename réussi, échec réarmé via le quota GPU existant. Les exceptions de journalisation ne doivent pas invalider une sauvegarde ni arrêter la fermeture ; marqueur launcher conservé. Le propriétaire Linux `vk_pipeline_cache.cpp` reçoit le contrôle des résultats/taille, staging atomique, drain des workers à la fermeture et suppression des lectures de taille redondantes. Pas de modification de format/version cache ni de politique PS5 de compilation/admission. CMake sélectionne directement ces sources ; le générateur historique n'est plus une entrée de build. L'ancienne gate moteur exécute maintenant le témoin vendor sur les vrais corps C++ des deux propriétaires, avec pilote simulé et fichiers réels (rejets, identité, écriture/rename, logging, concurrence, O0/O2 UBSan). Inverse exact du blob natif précédent vérifié ; exécution du témoin intégré non confirmée. Limites : pas de preuve de réduction de stutter sur FC27, ni de persistance réelle RADV/PS5 ; le contrôle portable ne prétend pas authentifier tout le contenu interne du blob. Pas de relance manuelle ni build PS5.


07/12 — **MME / exact indexed indirect span (NS1/NS2)** : vendor `1154fb8f8da52bf4744b8896e1e13fffd7845fff`, active `macro.cpp` (native selection in headless/CMakeLists.txt). Lichii `d0d1d659` and EglantinePS5 `75a552ff` both request stride × draw count; Vulkan vkCmdDrawIndexedIndirectCount requires only (count − 1) × stride + sizeof(VkDrawIndexedIndirectCommand). Encore now admits the exact span with widened arithmetic before state mutation, avoiding false rejection when trailing padding is unmapped. Existing C++ fragment witness extended, not yet executed at publication. No GPU gather, PS5 build or console qualification inferred.


07/12 — **MME / nonzero indexed indirect start and incomplete arguments** : vendor `29593971ead93c26f0b2f19dab9e4396078a55c4`. Active native macro owner previously bound command zero for all starts although its indexed fallback (also present in Lichii and Eglantine) indexes the absolute command and writes the absolute DrawID. Nonzero starts now use that existing fallback before mutation; start zero retains indirect execution. Array/indexed single-draw Execute and Fallback validate five/six argument words before indexing. Existing extracted C++ witness extended; no host or PS5 execution claimed. This is a correctness fallback, not GPU gather or a performance improvement.


07/12 — **MME byte-count / topology indirecte non native (NS1/NS2)** : vendor `1508f1c93df4ccc44c78a53c710ebd67ba8c59ed`. L'entrée HLE byte-count ne vérifiait pas Quads/QuadStrip/Polygon avant DrawArrayIndirect ; le rasterizer Vulkan actif écarte explicitement Quads/QuadStrip. Routage vers le fallback DrawArray existant, avant la publication de l'état indirect. Comparaison Lichii `d0d1d659` et EglantinePS5 `75a552ff` ; divergence conservée volontairement pour la fidélité Encore. Le témoin C++ hôte réutilisé vérifie la décision de routage ; build PS5 et image console non qualifiés.


07/12 — **MME / bornage mémoire des macros natives** : vendor `3f79dd38efdb1b062f406e6c9de64d50a55202ad` puis `4b2585daf1456bfad9d1061ffe9050ec33684f72`. Accès HLE aux paramètres incomplets, scratch CBUF (cinq paires), six pipelines, cinq bind groups, macro interprétée vide et clear multirendu protégés avant leurs consommateurs. `HLE_ClearConstBuffer` convertit les blocs 16 octets en mots 32 bits après vérification des bornes de la source zéro et de la taille CBUF ; évite lecture hors tampon et écriture hors région. Comparaison Lichii `d0d1d659` / EglantinePS5 `75a552ff` ; garde PS5 active, pas de régression ou gain console présumé. Témoin natif existant étendu sous UBSan (à exécuter) ; gel PS5 maintenu.


07/12 — **MME ClearMemory / bounded zero upload (NS1/NS2)** : vendor `9a2416e2ee17ca19b966c8c4b9aeaef29d760c90`. Le producteur `HLE_ClearMemory` refusait implicitement les tailles >64 Mio via le moteur `engine_upload.cpp` mais allouait avant tout le vecteur de zéro pouvant atteindre ~1 Gio. Admission désormais synchronisée avec la limite réelle `EngineUpload::State::ProcessExec` avant tout redimensionnement ; compte des mots arrondi au supérieur pour couvrir les fins de 1 à 3 octets sans dépasser les octets demandés (le consommateur `ProcessData` tronque la dernière copie). Témoin natif existant étendu pour 0/1/3/4/5 octets, limite exacte et rejet au-delà, sans compilation console ni résultat de gameplay revendiqué.


07/12 — **MME interpreter / opcode et paramètres hors plage (NS1/NS2)** : vendor `4dd5a6f8570c027d296c16355fa53e8f3276ce8e`. `MacroInterpreterImpl::Step` écarte un PC non aligné ou situé hors du code avant `GetOpcode`. Un `FetchParameter` épuisé déclenche un sentinelle d'arrêt, et `Send` n'émet aucune écriture GPU à partir d'une donnée fabriquée. Les instructions valides gardent leur flux et l'assertion de consommation complète. Comparé à Lichii `d0d1d659` et EglantinePS5 `75a552ff` ; témoin C++ source-extrait UBSan ajouté au script MME existant, non équivalent à l'exécution JIT ou à une validation PS5.


07/12 — **MME JIT x64 / sous-flux paramètres et labels (NS1/NS2)** : vendor `e9dd95b71b6ca12c596df7314e4086e288b4f8a7`, `5f3e5ddc7614f19db33821b42dd664bd2f9873c7`. En JIT x64, `Compile_FetchParameter` revenait de `MacroJIT_ErrorThunk` sans saut ni exception puis lisait hors plage `dword[PARAMETERS]` ; désormais sortie `end_of_code` après restauration des registres, et packet vide refusé avant arithmétique sur pointeur nul. Les branches négatives ou hors code utilisent `end_of_code` uniquement lorsqu'elles sont prises, les non prises conservent leur chemin ; `Exit` final sans délai n'émet plus de label non lié. Comparaison horizontale Lichii `d0d1d659` et EglantinePS5 `75a552ff` ; divergence causale du C++ actif Encore. Témoins ciblés de contrat et arithmétique host UBSan (pas une qualification JIT native, PS5 ou gameplay).


07/12 — **MME JIT x64 / taille du code invité** : vendor `0b68f87d7ca72e09b5c67036619cbbabe1da0c6f`. `MacroEngine::Compile` n'admet le JIT que lorsque le nombre d'opcodes tient dans `labels` et `delay_skip` (deux tableaux réels de `MAX_CODE_SIZE` éléments). Les macroprogrammes plus longs réutilisent l'interpréteur actif au lieu de dépasser les tableaux durant la compilation. Vérification statique couplée au témoin MME déjà présent ; pas d'affirmation de performance ni de succès console.


07/12 — **MME READ / index de registre Maxwell (NS1/NS2)** : vendor `f5061cc51921c249bbaac887c3aca7fedfb9b049`. `MacroInterpreterImpl::Step` arrête la macro avant `GetRegisterValue` pour tout index >= `Regs::NUM_REGS` ; `MacroJITx64Impl::Compile_Read` émet désormais une comparaison inconditionnelle avant la lecture `reg_array[RESULT]`, même avec `optimizer.enable_asserts=false`. L'assertion de diagnostic en mode debug est conservée. Le témoin C++ source-extrait vérifie la limite exclusive `0xE00` et les index invalides ; validation JIT/console toujours ouverte.


07/12 — **P0 SSBO alignement/GMMU discontinu (CI)** : vendor `323548a85fa008649702ad4dc98ac9d87bcc7fc4`. Échec avéré de `Encore core fast gate`, job `47870055609`, témoin `check-native-graphics-buffer-slot-bounds-host.py` / `ssbo.cpp:114` : une translation GPU réelle désalignée peut pointer vers une adresse physique incompatible avec la translation alignée. `StorageBufferBinding` vérifie maintenant `aligned_cpu + (gpu - aligned_gpu) == cpu` avec addition bornée avant toute publication `Binding`. La CI ne doit plus accepter un mauvais buffer ou un wrap physique. Témoin C++ source-extrait enrichi pour remap, incohérence et overflow, test hôte à mesurer ; pas de console PS5 exécutée.


07/12 — **P0 SSBO fragmentés écrits / alias sparse exigé (NS1/NS2)** : vendor `c9e4445f4e337db09f2175fd58390eed85e2ec5b`. `MultiRangeBufferCache::Get` reçoit le caractère écrivable du descripteur, rejette les mappings non compatibles AVANT hashes/allocations, refuse la réutilisation d'un gather de lecture sur une écriture et n'alloue pas de copie gathered si `CreateSparse` échoue. Chaînes native `vk_multi_range_buffer_cost.cpp`, portable `vk_multi_range_buffer.cpp`, header ABI et appel `vk_buffer_cache` synchronisés. Miroir réellement compilé PS5 `headless/vk_buffer_cache_shutdown_ps5.cpp` et générateur F07 mis en parité ; témoin O0/O2 PS5/desktop enrichi. C'est un refus sûr, pas une implémentation du scatter-back ni une preuve de gameplay.


07/12 — **P0 reprise d'une écriture SSBO sparse après échec transitoire** : vendor `0d254ce35819b3c47748a07da3951d372cf52415`. Lorsqu'un gather lu avait été conservé au cache après une tentative sparse infructueuse, les écritures ultérieures sur la même géométrie restaient refusées. `MultiRangeBufferCache::Get` tente désormais de créer l'alias sparse, ne détruit pas l'ancien gather si l'opération échoue, et ne retire le gather (tick GPU) qu'après réussite. Adresse BDA et dirty flag renouvelés. Implémentations natives et portables synchronisées ; générateur et témoin C++ source-extrait UBSan O0/O2 mis en parité. Limites : pas de scatter-back, pas de test GPU PS5.


07/12 — **P0 SSBO en bout d'espace GPU virtuel (NS1/NS2)** : vendor `b89a98637a54bbdf857095f5f6044ff650a5f2bf`. `StorageBufferBinding` refusait les dépassements de `gpu_addr+size` pour une lecture arrondie en pages, mais pas pour les écritures. Protection commune avant AlignDown, GMMU, cache virtuel et publication descripteur : borne exclusive `size <= maxGPUVA - gpu_addr`. Témoin natif existant étendu pour frontière exacte et débordement d'un octet, sans relâcher les vérifications GMMU antérieures. À confirmer CI et PS5.


07/12 — **P0 texture/image graphics handles hors CBUF Maxwell (NS1/NS2)** : vendor `c149717db1e00c15e4a28428e6134128e8141201`. Le consommateur réel `GraphicsPipeline::ConfigureImpl` lisait `cbufs[desc.cbuf_index]` et `cbufs[desc.secondary_cbuf_index]` derrière de simples ASSERT, sans admission de bornes en release ; `index << desc.size_shift` autorisait un décalage >=32. Admission de l'ensemble des descripteurs effectivement utilisés, avant lecture d'un handle ; conservation des sentinelles immédiates et des handles d'attribut uniquement dans le coût natif qui les consomme, rejet sûr du cas non pris en charge dans l'owner portable. Code GPU cost/portable, générateur et témoin C++ source-extrait UBSan O0/O2 synchronisés. Pas d'affirmation de gameplay PS5.


07/12 — **P0 texture/image Kepler compute CBUF hors plage (NS1/NS2)** : vendor `ef420a1eaf9bfff7497e0e60e0569e581fe5ea1a`. `ComputePipeline::Configure` lisait `qmd.const_buffer_enable_mask >> desc.cbuf_index` et `cbufs[desc.cbuf_index]` / secondary sans garde release. L'admission vérifie index primaire/secondaire, enable bit, `size_shift<32`, immédiats uniques, sur les quatre familles de descripteurs AVANT l'allocation de la queue GPU et les écritures BufferCache. Cost PS5 et portable synchronisés, générateur et témoin UBSan 2×2 source-extrait inclus. Le chemin natif Ampere `ConfigureNative` conserve sa propre admission de ressources. Pas de succès jeu/console revendiqué.


07/12 — **Préservation des reçus FC27 après garde CBUF Vulkan** : vendor `c85c2f02e70f6cd40289ae36ec572e0e54764423`. Échec réel du workflow `FC27 dynamic texture table with fixed sampler` (`47874383369`) causé par la première empreinte stricte `vk_graphics_pipeline_cost.cpp` datée d'avant les nouveaux gardes. `tests/native_msaa_handle_receipt.py` conserve tous les hashes et hunks historiques : une inversion des seuls gardes graphics/Kepler compute est autorisée UNIQUEMENT sur les quatre blobs exacts courants, avec assertion de l'empreinte Git originale après inversion. Les tests de fidélité FC27 restent inchangés et ne sont pas affaiblis. La validation CI doit confirmer cet état ; build PS5 toujours gelé.


07/12 — **P0 draws indirects/count : propriétaire cache C++ sans handle GPU** : vendor `8544afa53cb6c713e80e0fecbcea98e51d49dd9c`. Le moteur vérifiait seulement que le slot et le pointeur `Buffer*` existent ; une allocation GPU échouée ou le fallback pouvait franchir `GetDrawIndirectBuffer/Count` jusqu'aux commandes Vulkan/GL. Les deux getters et `BindHostDrawIndirectBuffers` rejettent désormais `!Handle()` et les buffers `IsFallback()`, avant `MarkUsage` ou `SynchronizeBuffer`. Témoin C++ source-extrait UBSan O0/O2 conservé et étendu (indirect/count, allocation nulle, fallback, zéro side effect). Pas de prise en charge annoncée pour commandes fragmentées.


07/12 — **P0 texture handles CBUF arrays offset wrap (graphics/Kepler)** : vendor `35d0ec3f9f997f390169f05094f601431bcf4909`, reçu FC27 `09d87d9ab6cb78d4e905d49fbba324e8655ab3b7`. Les gardes précédents limitaient `size_shift<32`, mais `index << size_shift` puis `cbuf_offset + ...` pouvaient envelopper à 32 bits pour le dernier élément. Les quatre consommateurs réels valident désormais le dernier mot primaire et secondaire dynamique en 64 bits, sans modifier l'adressage des secondaires statiques. Générateur PS5, tests source-extraits graphics/compute UBSan O0/O2 et inverse de reçu par SHA exact synchronisés ; aucun résultat console allégué.


07/12 — **P0 GMMU VirtualRangeCache après invalidation overflow** : vendor `c3d1d2033d4bfdfd18240ac72afe1db19ba5f33f`. Défaut également présent dans les références Lichii/Eglantine : Unmap fusionnait des intervalles par additions u64 non bornées, ApplyDeferred testait les intersections avec des fins susceptibles de boucler, Query pouvait réutiliser un propriétaire physique incohérent. Le C++ actif valide les plages virtuelles et physiques, invalide tout le cache si l'Unmap déborde, calcule les intersections sans overflow. Le CMake PS5 maintient une seule sélection du propriétaire. Le témoin existant compile l'implémentation réelle VirtualRangeCache avec GMMU simulée sous UBSan O0/O2 (segments, remap, trou, alias, intervalle haut, coalescence). Validation console non effectuée.


07/12 — P1 indexed Quads/QuadStrip: fin de tableau non consommée. Vendor 1d3d0395ba79bfc69500cf9adbf330038675cc98. PlanQuadIndexConversion exigeait la lecture de tous les indices déclarés, y compris les derniers indices incomplets d'un Quad, ou le dernier indice impair d'un QuadStrip. Pourtant le shader compute ne consomme que quads: primitive*4+[0..3], strip: primitive*2+[0..3] ; des index valides pouvaient être rejetés lorsque le BufferCache s'arrêtait au dernier index réellement exploitable. Le planner borne désormais consumed_indexes depuis le nombre exact de primitives complètes, en conservant l'alignement SSBO, les contrôles de taille et les limites de dispatch. Témoins natifs source-extraits étendus aux fins incomplètes, juste-à-la-limite et trop courtes ; pas de claim de gameplay PS5, pas de support QuadIndirect ajouté.


07/12 — P1 Quads/QuadStrip index admission: suivi du dernier consommateur. Vendor ac5a2e058406c1fb682d699c28775e81f311df5e. Le premier correctif de PlanQuadIndexConversion était inopérant lorsque ValidateIndexBinding vérifiait (first+count)*element_bytes avant la conversion GPU. Le BufferCache commun utilise désormais le nombre de sommets des seules primitives complètes pour les draws Vulkan directs (Quads: floor(count/4)*4 ; QuadStrip: floor((count-2)/2)*2+2). Le chemin OpenGL et l'indirect conservent leurs admissions propres. Le témoin C++ source-extrait couvre Vulkan/GL, triangles, fins incomplètes, juste-à-la-limite et dépassement, sans affaiblir les contrôles antérieurs. Pas de console PS5 exécutée.
