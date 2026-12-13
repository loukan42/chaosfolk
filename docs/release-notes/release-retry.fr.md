# Relancer la fermeture d’un navigateur

Si la fermeture échoue après la sauvegarde, relancez `chaosfolk release h01`
avec le même identifiant dans la même session en cours. Chaosfolk réutilise
le fichier et ne répète pas l’écriture du journal si elle a déjà abouti.
Après la fermeture, `save-state` permet toujours de copier ce fichier.

Si le fichier a disparu ou est illisible au nouvel essai, la commande signale
le problème sans fermer le navigateur. Restaurez le fichier d’origine avant de
réessayer. Ce mécanisme ne couvre pas un redémarrage du moteur.

[English version](release-retry.en.md)
