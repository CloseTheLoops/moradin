# Review instructions

Failure in this repo means <the worst thing a bug can cause here, e.g. "money moves without a cap" or "someone sees another user's data">. That is always Important.

- A claim about behaviour needs a file and a line as evidence.
- If a bug is part of a pattern, say so, so every case gets fixed.
- When <this part> changes, check <what broke there last time>.
- Skip lockfiles, generated code, and anything scripts/check.sh already checks.
- Style and naming are a Nit. Report five of those at most; nits never fail a review.
