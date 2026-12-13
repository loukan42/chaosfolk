# Retrying a browser release

If the browser fails to close after saving its state, repeat
`chaosfolk release h01` with the same user ID in the same running session.
Chaosfolk reuses the saved file and skips the journal entry if it already
completed. After the browser closes, `save-state` can still copy that file.

If the saved file is missing or unreadable on retry, the command reports
the problem instead of closing the browser. Restore the original file before
retrying. This is not recovery after an engine restart.

[Version française](release-retry.fr.md)
