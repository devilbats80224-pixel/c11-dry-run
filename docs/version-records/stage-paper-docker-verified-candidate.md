# Stage exact C11 paper Docker candidate without per-version signing

The host now has one repeatable staging transaction for a stopped candidate:
inherit the verified prior Docker settings, refuse a live writer or changed
ledger, create the exact image, inspect its returned identity and settings,
and recheck the original state. No password, key or release ticket is issued.
The host regression exercises two distinct image IDs and denies an active
writer before creation or a change after creation. This covers host staging
only. It does not replace the exact final image startup test, authorized
operator, original ledger handoff or first real close.
