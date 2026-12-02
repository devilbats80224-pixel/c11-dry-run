# Original compiled paper-Worker ticket registration

Base: integration #169 at `1f50be25a408445f49576cbef6f2fae523d5c359`.
This change is separate from the integration draft, and authorizes no merge,
deployment, active service changes, or real trades.

An inherited coordinator limit admitted at most 96 original scheduled
tickets per close, even across newly verified roster generations. It ran
before any exchange I/O and was not provider rate limiting. Removing that
limit does not change row/page size, exact scope, current feed eligibility,
same-lane idempotency, warm input, any strategy rule, or exchange-directed
429/418 pauses. Old generations still clear their coordinator state and
cannot register against the new current marker.

In the isolated installed production binding, six successive same-close
generations each offer 20 genuine-shaped original warm tasks. Before the
change 96 of 120 register, with ticket 97 first rejected. After it all 120
register, old generations and same-scope duplicate IDs/lane claims refuse,
and the same broker still respects action on 429/418 and Retry-After. This
is owner admission evidence, not an exchange traffic or resource promise.
