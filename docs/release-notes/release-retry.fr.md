# Relancer la fermeture d’un navigateur

Si la fermeture échoue après la sauvegarde, relancez `chaosfolk release h01`
avec le même identifiant dans la même session en cours. Chaosfolk réutilise
le fichier et ne répète pas l’écriture du journal si elle a déjà abouti.
Après la fermeture, `save-state` permet toujours de copier ce fichier.

Si le fichier a disparu, est illisible ou contient des données différentes,
le navigateur reste ouvert au nouvel essai. Après la fermeture, `save-state`
vérifie aussi le fichier avant de copier son contenu. Restaurez le fichier
d'origine, pas la sauvegarde d'un autre utilisateur. L'indentation et l'ordre
des clés JSON peuvent changer. Ce mécanisme ne couvre pas un redémarrage
du moteur.

[English version](release-retry.en.md)
