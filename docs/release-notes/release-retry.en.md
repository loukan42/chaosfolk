# Retrying a browser release

If the browser fails to close after saving its state, repeat
`chaosfolk release h01` with the same user ID in the same running session.
Chaosfolk reuses the saved file and skips the journal entry if it already
completed. After the browser closes, `save-state` can still copy that file.

If the saved file is missing, unreadable or has different contents, retrying
will leave the browser open. After a successful release, `save-state` also
checks the file before writing to its destination. Restore the original
snapshot, not another user's backup. Changes to indentation or JSON object
key order do not matter. This is not recovery after an engine restart.

[Version française](release-retry.fr.md)
