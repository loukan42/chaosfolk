# Tester dans Chromium, Firefox et WebKit

Un dérivé de Chaosfolk a ajouté un mode multi-navigateurs après un essai sur le terrain. Cette version
le reprend dans le moteur. Jusqu'ici une séance gardait un seul navigateur pour tous les humains
simulés, et seuls `replay`, `regression run` et `visual capture` savaient changer de moteur, à la main.

## Ce que vous pouvez faire maintenant

- **Répartir les humains entre les navigateurs.** `chaosfolk draw --browsers chromium,firefox,webkit`
  donne un moteur à chaque humain tiré, à parts égales, dans un ordre tiré de la graine. La fiche nomme
  le navigateur et le moteur y ouvre l'humain. Sans l'option, une même graine tire exactement ce
  qu'elle tirait avant.
- **Rejouer un parcours dans chaque navigateur.** `chaosfolk browsers scenario.json --browsers
  chromium,firefox,webkit --devices desktop,mobile` rejoue le même chemin sans modèle, avec une capture
  et une mesure de débordement après chaque étape, et compare chaque navigateur au premier. Un verdict
  différent, une erreur JavaScript vue dans un seul moteur ou une page qui déborde est un écart. Le
  rapport gagne une section **Navigateurs** avec le tableau des verdicts et les captures de chaque écart.
- **Garder le navigateur où un défaut a été vu.** `extract` note le navigateur de l'humain dans le
  scénario, `replay` et `regression export` le reprennent : un défaut vu dans Firefox se rejoue dans
  Firefox. `--channel` impose toujours un seul navigateur.
- **Installer les moteurs utiles.** `chaosfolk install-browser firefox webkit` (Chromium reste le choix
  par défaut) et `chaosfolk check` liste les trois moteurs. L'absence de Firefox ou de WebKit ne fait
  pas échouer la vérification : ils ne servent qu'à ces options.

## Ce qui change dans le moteur

- Firefox refuse `is_mobile` (Playwright lève une erreur à l'ouverture du contexte) : il garde la taille,
  le toucher et la densité de pixels de l'appareil. L'agent utilisateur du téléphone suit le moteur,
  Firefox pour Android ou un iPhone pour WebKit : une page qui le lit ne doit pas croire voir Chrome.
- Un moteur non installé est une erreur, jamais un repli silencieux sur Chromium.
- Un test de régression exporté se lance dans le moteur où son scénario a été joué, et
  `CHAOSFOLK_BROWSER` garde la priorité.

## Limites

- WebKit approche Safari. Il ne remplace pas un vrai iPhone ou un vrai Mac.
- Un écart est à regarder, ce n'est pas encore un défaut : le confirmer par `replay --times 3` dans ce
  navigateur.
- Un scénario coordonné se joue dans un seul navigateur : `extract` refuse des humains qui ont joué dans
  des navigateurs différents.
- La CI n'installe que Chromium : les cas qui ouvrent Firefox et WebKit y sont sautés. Ils tournent là où
  les trois moteurs sont installés (`chaosfolk install-browser chromium firefox webkit`).

Guide : [docs/browsers.md](../browsers.md). Tests : `tests/test_browsers.py`.
