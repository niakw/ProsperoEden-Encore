# FC27 — solution du fond noir (menu et match)

Titre : `0100C49025D3E000` (FC27). Validé sur console PS5 le 18/12 soir :
plus de fond noir dans le menu, plus de fond noir en match. Session de 508 s,
`gpu_completed=91200`, 3229 présentations (`[ps5-gpu-present] frames=3229`).

## Symptôme

Le jeu lance des GPFIFO et la manette répond, mais l'image est noire (parfois
seul le HUD est visible). Dans `user/log/eden_log.txt`, le moteur refuse des
pipelines :

- `CreateGraphicsPipeline` : `Distinct bindless handle phi arms is not implemented`
- `CreateGraphicsPipeline` / `CreateComputePipeline` :
  `Cyclic bindless handle expression is not implemented`

## Cause

Les shaders FC27 construisent un *handle* de texture dynamique à partir d'un
`Phi` (deux bras de handle, ou une expression cyclique de boucle). Ces bras ne
sont pas des constantes : on ne peut pas choisir un descripteur à la
compilation. Le traducteur refusait ces formes, donc les pipelines n'étaient
jamais créés et rien n'était dessiné.

Le point important : la cause est **le refus des programmes de handle
bindless dynamiques**, pas le GPFIFO, pas la manette, pas la mémoire.

## Solution intégrée

- Vendor `8d0107aab` : les programmes de handle dynamiques sont acceptés au
  moment du draw (programme de handle évalué avec les vraies valeurs du
  guest) et un repli BFS est utilisé pour les expressions de handle non
  constantes. Les tests hors-ligne sur les 6 captures de shader FC27 donnent
  `IR_ACCEPTED` (4 refus « Distinct » + 2 refus « Cyclic » reproduits avant,
  acceptés après).
- Moteur `5ea902997` : épingle ce vendor. Le build PS5
  [run #50379009261](https://github.com/niakw/ProsperoEden-Encore/actions/runs/50379009261)
  (`publish=false`) est vert.
- Ne pas changer `CACHE_VERSION` (v22) sans vérifier les caches Vulkan : les
  anciens `FileEnvironment` peuvent contenir des types de textures
  spécialisés avant normalisation.

## Garde-fous

- Ne pas casser le chemin NS1 statique : les handles constants gardent leur
  évaluation existante.
- Les refus stricts restent pour les formes réellement non représentables ;
  ne pas élargir un refus sans test de capture.
- Le correctif ne touche ni l'ordre des barrières, ni la présentation.

## Vérifier si le défaut revient

1. Chercher dans `user/log/eden_log.txt` :
   `grep -E "bindless handle|CreateGraphicsPipeline|CreateComputePipeline" eden_log.txt`
   Les messages « Distinct bindless handle phi arms » ou « Cyclic bindless
   handle expression » signalent le retour du refus.
2. Vérifier que le vendor exécuté contient bien `8d0107aab` dans le journal de
   build / l'artefact.
3. Rejouer les captures `ns1_failed_shader_*.bin` avec les outils de rejeu
   hors-ligne : attendu `IR_ACCEPTED`.
4. En session console, vérifier `EDEN_VULKAN_SHADER_REJECT` (doit être absent)
   et `EDEN_FRAME_DRAW_DROP reason=no_pipeline` (doit rester à 0).
5. Si le refus revient après une mise à jour du traducteur : comparer avec
   Lichii (référence PC) et EglantinePS5 (référence PS5) sur le même shader
   avant de relâcher une validation.

## Résultat console du 18/12 (pour mémoire)

- Confirmation 19/12 (build #6109 `e2b7ccdba`) : fond noir non revenu, session
  534 s, `gpu_completed=86528`, `result.tsv` PASS. Les saccades à 30 FPS et les
  retards HUD/texte persistent ; voir l'entrée 19/12 du suivi F07.

- FC27 : menu et match visibles, 3229 présentations, session propre
  `shortcut_return_to_menu` puis `core_shutdown` / `core_destroyed` PASS.
- Les défauts NS2 simultanés (Pokopia, MKW, DKB) sont indépendants de ce
  correctif.
